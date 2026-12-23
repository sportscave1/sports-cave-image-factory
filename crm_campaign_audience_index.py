"""Worker-local Shopify projection for aggregate display only.

No addresses, names, URLs, templates, order history or sendable snapshots.
Each generation is replaced as a unit. Publication and sending bypass this module.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
import logging
import math
import time

from crm_buyer_segments import member_ids, snapshot_key, validate_ids
from crm_campaign_review_reads import identity_stream, selected_profiles
from crm_campaign_segments import sources
from crm_logic import date, eligibility, marketing_state, now, recipient_hash
from crm_native_unsubscribe import native_unsubscribe_url
from crm_shopify import MEMBERSHIPS

LOG = logging.getLogger(__name__)
LIFETIME = 300
MAX_CHANGES = 16


def compact(customer):
    ok, reason = eligibility(customer)
    return (recipient_hash(customer.get('email')), marketing_state(customer), reason,
            bool(ok and native_unsubscribe_url(customer)))


@dataclass(frozen=True)
class View:
    scope: str
    revision: dict
    started: float
    contacts: dict
    markets: dict
    bindings: dict
    sports: dict
    sport_stamp: float
    seen: frozenset = frozenset()

    def members(self, doc, timestamp):
        if (not doc.get('market_audience') or doc.get('campaign_key','').startswith('sc_journal_')
                or doc.get('market') not in self.markets or not 0 <= timestamp-self.started < LIFETIME):
            return None
        members = self.markets[doc['market']]
        selected = doc.get('shopify_segment_ids', [])
        if selected:
            validate_ids(selected)
            if (doc.get('shopify_segment_store') != self.scope or not 0 <= timestamp-self.sport_stamp < LIFETIME
                    or not set(selected).issubset(self.sports)):
                return None
            members = members.intersection(set().union(*(self.sports[k] for k in selected)))
        if len(members) > 20000 or not self.contacts.keys() >= members:
            return None
        return members


def rebuild(shop, store, revision):
    started = time.time()
    definitions = sources(shop, store)
    markets = {market: frozenset(shop.campaign_member_ids(row['query']))
               for market,row in definitions.items()}
    contacts = {c['id']:compact(c) for c in identity_stream(shop,time.monotonic()+90)}
    if any(not ids.issubset(contacts) for ids in markets.values()):
        raise ValueError('Incomplete market profiles')
    sports, stamp = buyer_sets(shop,store)
    return View(shop.namespace,revision,started,contacts,markets,
                {key:r['id'] for key,r in definitions.items()},sports,stamp)


def buyer_sets(shop,store):
    buyers = store.state(snapshot_key(shop)) or {}
    stamp = buyers.get('source_at',buyers.get('timestamp',0))
    if not stamp or not 0 <= time.time()-stamp < LIFETIME:
        return {},0
    # A newly built index must not revive a buyer list from before a change.
    if store.q("""SELECT 1 FROM crm_webhook_events
        WHERE provider='shopify' AND received_at>=to_timestamp(%s)
          AND (topic LIKE 'customers%%' OR topic LIKE 'orders/%%' OR topic LIKE 'segments/%%')
        LIMIT 1""",(stamp,)):
        return {},0
    return {key:frozenset(row['members']) for key,row in buyers.get('segments',{}).items()},stamp


def changed_memberships(shop, customer, ids):
    if not ids:return set()
    result=shop.query(MEMBERSHIPS,{'id':customer,'segments':sorted(ids)},
                      'campaign membership refresh',0,True)['customerSegmentMembership']['memberships']
    if (len(result)!=len(ids) or {r['segmentId'] for r in result}!=ids
            or any(type(r.get('isMember')) is not bool for r in result)):
        raise ValueError('Incomplete segment memberships')
    return {r['segmentId'] for r in result if r['isMember']}


def update(view, shop, store, revision):
    """Re-read affected identities from Shopify. Signed notifications are hints only."""
    events = store.q("""SELECT event_id,topic,related_customer_id FROM crm_webhook_events
        WHERE provider='shopify' AND received_at>=to_timestamp(%s)
          AND (topic LIKE 'customers%%' OR topic LIKE 'orders/%%' OR topic LIKE 'segments/%%')
        ORDER BY received_at,event_id LIMIT 501""",(min(view.started,view.sport_stamp or view.started)-5,))
    new = [e for e in events if e['event_id'] not in view.seen]
    if len(events)>500 or any(e['topic'].startswith('segments/') for e in new):
        return None
    removed = {e['related_customer_id'] for e in new if e['topic'] in ('customers/delete','customers/redact')}
    changed = {e['related_customer_id'] for e in new} - removed
    if len(changed)>MAX_CHANGES or not all(changed | removed):
        return None
    if not new:return replace(view,revision=revision)
    rows = shop.campaign_customer_batch(sorted(changed)) if changed else []
    if len(rows)!=len(changed) or {r['id'] for r in rows}!=changed:
        return None
    contacts = dict(view.contacts)
    for key in removed:contacts.pop(key,None)
    markets = {k:set(v)-(removed | changed) for k,v in view.markets.items()}
    sports = {k:set(v)-(removed | changed) for k,v in view.sports.items()}
    segments = (set(view.bindings.values())-{None}) | set(sports)
    if changed and None in view.bindings.values():
        # A custom query without a bound segment cannot be inferred from address fields.
        definitions=sources(shop,store)
        for market,identity in view.bindings.items():
            if not identity:
                markets[market]=set(shop.campaign_member_ids(definitions[market]['query']))-removed
    for customer in rows:
        key=customer['id']
        contacts[key]=compact(customer)
        member=changed_memberships(shop,key,segments)
        if (customer.get('emailMarketingConsent') or {}).get('marketingState')=='SUBSCRIBED':
            for market,identity in view.bindings.items():
                if identity in member:markets[market].add(key)
        for identity in member.intersection(sports):sports[identity].add(key)
    return replace(view,revision=revision,contacts=contacts,markets=markets,sports=sports,
                   seen=view.seen.union(e['event_id'] for e in new))


def cold_count(shop,store,doc):
    """Read the requested native selection while the full index warms up.
    Do not publish a partial generation or retain the profiles.
    """
    started=time.time()
    members=member_ids(shop,store,doc)
    profiles,conflicts=selected_profiles(shop,members)
    contacts={k:compact(c) for k,c in profiles.items()}
    view=View(shop.namespace,{},started,contacts,{},{},{},0)
    return summarize(view,members,store,doc.get('smart_hours',16),now(),conflicts)


def summarize(view, members, store, hours, at, conflicts=frozenset()):
    """Count each address once, with the most recent accepted submission controlling expiry."""
    suppressed,customer_ids=store.active_suppression_hashes()
    addresses={view.contacts[key][0] for key in members}
    rows=store.q("""SELECT recipient_hash,max(first_submitted_at) AS submitted
        FROM crm_marketing_sends WHERE NOT test_send AND status='ACCEPTED'
        AND provider_email_id IS NOT NULL AND first_submitted_at>=%s
        AND recipient_hash=ANY(%s) GROUP BY recipient_hash""",
        (at-timedelta(hours=hours),sorted(addresses))) if addresses else []
    holds={r['recipient_hash']:date(r['submitted'])+timedelta(hours=hours) for r in rows}
    states=defaultdict(set)
    for hashed,state,_,_ in view.contacts.values():
        if hashed in addresses:states[hashed].add(state)
    allowed=set()
    excluded=Counter()
    waiting={}
    for key in sorted(members):
        hashed,state,reason,has_url=view.contacts[key]
        if hashed in conflicts or len(states[hashed])>1:reason='conflicting_consent'
        elif not reason and (key in customer_ids or hashed in suppressed):reason='local_suppression'
        elif not reason and hashed in holds:
            reason='smart_sending'
            if has_url:waiting[hashed]=holds[hashed]
        elif not reason and hashed in allowed:reason='duplicate'
        if reason:excluded[reason]+=1
        elif not has_url:raise ValueError('Missing Shopify marketing unsubscribe URL')
        else:allowed.add(hashed)
    result=dict(members=len(members),eligible=len(allowed),excluded=dict(excluded),
                complete=True,checked_at=at.isoformat(),source_at=view.started)
    if waiting:
        # The existing cutoff includes equality. Show the first whole second after expiry.
        buckets=Counter(math.floor(t.timestamp())+1 for t in waiting.values())
        times=sorted(buckets)
        result['smart_release']=dict(hours=hours,total=len(waiting),first=times[0],last=times[-1],
                                     upcoming=[[t,buckets[t]] for t in times[:5]],
                                     buckets=[[t,buckets[t]] for t in times])
    return result


class Index:
    """One writer per worker. Never wait on a rebuild to serve a selection."""
    def __init__(self):
        self.view=None
        self.next_buyer_check=0

    def refresh(self,shop,store):
        revision=store.state('cache_version')
        previous=self.view
        candidate=None
        if (previous and previous.scope==shop.namespace
                and time.time()-previous.started<LIFETIME-75):
            if previous.revision==revision:
                if time.monotonic()<self.next_buyer_check:return
                self.next_buyer_check=time.monotonic()+30
                sports,stamp=buyer_sets(shop,store)
                if stamp>previous.sport_stamp:
                    self.view=replace(previous,sports=sports,sport_stamp=stamp)
                return
            candidate=update(previous,shop,store,revision)
        if candidate is None:candidate=rebuild(shop,store,revision)
        # A concurrent webhook makes this generation unreadable for newer
        # claims. Keep it as a base for the next incremental pass.
        self.view=candidate

    def run(self,shop,store,stop):
        backoff=5
        while not stop.is_set():
            try:
                with shop.delivery_budget(150):self.refresh(shop,store)
            except Exception as exc:
                LOG.warning('audience_projection_unavailable type=%s',type(exc).__name__)
                stop.wait(backoff)
                backoff=min(60,backoff*2)
            else:
                backoff=5
                stop.wait(5)

    def count(self,shop,store,doc,revision):
        view=self.view
        if not view or view.scope!=shop.namespace or view.revision!=revision:return None
        at=now()
        members=view.members(doc,at.timestamp())
        if members is None:return None
        result=summarize(view,members,store,doc.get('smart_hours',16),at)
        if doc.get('shopify_segment_ids'):
            result['source_at']=min(view.started,view.sport_stamp)
        if result['source_at']+LIFETIME <= time.time():return None
        return result
