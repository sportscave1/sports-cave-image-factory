"""Persistent workspace records on existing server-only CRM database connection."""
from copy import deepcopy
from crm_store import display_query
from datetime import timedelta
import json
import re
import uuid
from crm_brand_templates import BrandTemplates
from crm_navigation import require
from crm_campaign_content import settings, validate_document, new_document
from crm_email_blocks import legacy_blocks, PURPOSES
from crm_resend_marketing import single_email
from crm_tracking import asset_url, public_https
from crm_logic import now

DEFAULTS={'branding':{'logo':'','accent':'#b49450','font':'Arial','button_style':'Solid black','social_links':[]},
          'compliance':{'business':'Sports Cave','postal':'','postal_verified':False,'website':'https://www.sportscaveshop.com','privacy':'https://www.sportscaveshop.com/policies/privacy-policy','contact':'','identity_confirmed':False},
          'sending':{'smart_hours':16},
          'prompts':{'default':'Premium collector-focused copy. Concise and truthful.'}}


def admin(user):
    import os_accounts
    if not os_accounts.is_admin(user):raise PermissionError('Only an active administrator can change delivery settings.')


def validate_setting(key,value):
    if key not in DEFAULTS or not isinstance(value,dict):raise ValueError('Unknown workspace setting.')
    if key=='sending':
        value={k:v for k,v in value.items() if k!='internal_recipients'} # Ignore retired settings from older clients.
    if key=='prompts':
        if set(value)-({'default'}|set(PURPOSES)) or not all(isinstance(v,str) and len(v)<=6000 for v in value.values()):raise ValueError('Invalid prompt guidance.')
    elif set(value)!=set(DEFAULTS[key]):raise ValueError('Only non-secret workspace settings can be saved.')
    elif key=='sending':
        if type(value['smart_hours']) is not int or not 1<=value['smart_hours']<=168:raise ValueError('Smart Sending must be 1–168 hours.')
    elif key=='branding':
        if value['logo'] and not asset_url(value['logo']):raise ValueError('Use a durable public JPEG or PNG logo URL.')
        if not re.fullmatch(r'#[a-fA-F0-9]{6}',value['accent']) or value['font'] not in ('Arial','Georgia') or value['button_style'] not in ('Solid black','Outlined black'):raise ValueError('Use an approved email colour, font and button preset.')
        if not isinstance(value['social_links'],list) or len(value['social_links'])>5 or any(not public_https(v) for v in value['social_links']):raise ValueError('Use up to five confirmed HTTPS social links.')
    elif key=='compliance':
        if any(type(value[k]) is not bool for k in ('postal_verified','identity_confirmed')):raise ValueError('Confirm business identity explicitly.')
        for k in ('business','postal','website','privacy','contact'):
            if not isinstance(value[k],str) or len(value[k])>1000 or any(ord(c)<32 for c in value[k]):raise ValueError('Use short single-line business details.')
        if value['website'] and not public_https(value['website']):raise ValueError('Use a public HTTPS website.')
        if value['privacy'] and not public_https(value['privacy']):raise ValueError('Use a confirmed public HTTPS privacy page.')
        if value['contact'] and not single_email(value['contact']):raise ValueError('Use one valid business contact mailbox.')
    if len(json.dumps(value))>45000:raise ValueError('Setting too large.')


class WorkspaceRecords(BrandTemplates):
    def setting(self,key):
        if key not in DEFAULTS:raise ValueError('Unknown setting.')
        row=display_query(self, 'SELECT * FROM crm_workspace_settings WHERE key=%s',(key,),True)
        if row:
            row['value']={**deepcopy(DEFAULTS[key]),**row['value']}
            if key=='sending':row['value'].pop('internal_recipients',None)
            return row
        return {'key':key,'value':deepcopy(DEFAULTS[key]),'version':0}

    def save_setting(self,user,key,value,version):
        admin(user);validate_setting(key,value)
        if key=='sending':value={k:v for k,v in value.items() if k!='internal_recipients'}
        actor=str(user.get('id',''))
        with self.db() as conn:
            if version==0:
                row=conn.execute('INSERT INTO crm_workspace_settings(key,value,updated_by) VALUES(%s,%s::jsonb,%s) ON CONFLICT DO NOTHING RETURNING *',(key,json.dumps(value),actor)).fetchone()
            else:
                row=conn.execute('UPDATE crm_workspace_settings SET value=%s::jsonb,version=version+1,updated_by=%s,updated_at=now() WHERE key=%s AND version=%s RETURNING *',(json.dumps(value),actor,key,version)).fetchone()
            if not row:raise ValueError('Settings changed elsewhere. Reload before saving.')
            conn.execute('INSERT INTO crm_settings_history(key,version,value,actor) VALUES(%s,%s,%s::jsonb,%s)',(key,row['version'],json.dumps(value),actor))
            return row

    def render_settings(self,env=None):
        cfg=settings(env)
        business=self.setting('compliance')
        if business['version']:
            cfg.update({k:v for k,v in business['value'].items() if k not in ('website','privacy','contact') or v})
        cfg.update(self.setting('branding')['value'])
        return cfg

    def templates(self,archived=False):
        return self.q("SELECT * FROM crm_templates WHERE (archived_at IS NOT NULL)=%s AND content->>'format' IS DISTINCT FROM 'campaign_brand_section_v1' AND content->>'format' IS DISTINCT FROM 'campaign_delivery_v1' AND content->>'format' IS DISTINCT FROM 'automation_delivery_v1' ORDER BY updated_at DESC LIMIT 200",(archived,))

    def html_library(self,metadata=False):
        # A template used by an automation is managed by that workflow, not here.
        fields="t.id,t.name,t.version,t.kind,t.updated_at,jsonb_build_object('format',t.content->'format','library_group',t.content->'library_group') AS content" if metadata else 't.*'
        return self.q("""SELECT """+fields+""" FROM crm_templates t WHERE t.archived_at IS NULL
          AND t.kind='Campaign' AND t.content->>'format'='campaign_blocks_v1'
          AND NOT EXISTS (SELECT 1 FROM crm_automations a,
            jsonb_array_elements(a.steps) step WHERE step->>'template'=t.template_key)
          ORDER BY t.updated_at DESC LIMIT 200""")

    def template_document(self,row):
        if row['content'].get('format')=='campaign_brand_section_v1':raise ValueError('Load this template in Header or Footer.')
        if row['content'].get('format')=='campaign_blocks_v1':return deepcopy(row['content']['document'])
        # Legacy template rows and versions are preserved, usable as explicit snapshots.
        doc=new_document();c=row['content']
        doc['content'].update({k:str(c.get(k,'')) for k in ('subject','headline','body','cta_label','cta_url')})
        doc['content']['preheader']=str(c.get('preview',''))
        doc['blocks']=legacy_blocks(doc['content']);doc['type']='Custom'
        return doc

    def save_design(self,user,name,document,identity=None,version=None,*,library_group=None):
        require(user,'crm_templates_manage');validate_document(document)
        if not name.strip() or len(name)>150:raise ValueError('Use a template name of 1–150 characters.')
        doc=new_document();doc['type']=document['type'];doc['market']=document['market']
        doc['content']=deepcopy(document['content']);doc['blocks']=deepcopy(document.get('blocks') or legacy_blocks(document['content']))
        if 'content_mode' in document:doc.update(content_mode=document['content_mode'],custom_html=document.get('custom_html',''))
        if 'html_sections' in document:doc['html_sections']=deepcopy(document['html_sections'])
        if 'middle_sections' in document:doc['middle_sections']=deepcopy(document['middle_sections'])
        content={'format':'campaign_blocks_v1','document':doc}
        if library_group is not None:
            from crm_template_library import GROUPS
            if library_group not in GROUPS:raise ValueError('Choose a template group.')
            content['library_group']=library_group
        with self.db() as conn:
            if identity:
                if library_group is None:
                    previous=conn.execute('SELECT content FROM crm_templates WHERE id=%s',(identity,)).fetchone()
                    if previous and previous['content'].get('library_group'):content['library_group']=previous['content']['library_group']
                row=conn.execute("UPDATE crm_templates SET name=%s,content=%s::jsonb,version=version+1,updated_at=now() WHERE id=%s AND version=%s AND archived_at IS NULL AND content->>'format' IS DISTINCT FROM 'campaign_brand_section_v1' AND content->>'format' IS DISTINCT FROM 'campaign_delivery_v1' AND content->>'format' IS DISTINCT FROM 'automation_delivery_v1' RETURNING *",(name,json.dumps(content),identity,version)).fetchone()
            else:row=conn.execute("INSERT INTO crm_templates(template_key,name,kind,content) VALUES(%s,%s,'Campaign',%s::jsonb) RETURNING *",('design_'+uuid.uuid4().hex,name,json.dumps(content))).fetchone()
            if not row:raise ValueError('Template changed elsewhere or was archived. Reload before editing.')
            conn.execute('INSERT INTO crm_template_versions(template_id,version,content) VALUES(%s,%s,%s::jsonb)',(row['id'],row['version'],json.dumps(content)))
        from crm_template_cache import invalidate
        invalidate()
        return row

    def archive_design(self,user,identity,version):
        require(user,'crm_templates_manage')
        if not self.q("UPDATE crm_templates SET archived_at=now(),updated_at=now(),version=version+1 WHERE id=%s AND version=%s AND archived_at IS NULL AND content->>'format' IS DISTINCT FROM 'campaign_brand_section_v1' AND content->>'format' IS DISTINCT FROM 'campaign_delivery_v1' AND content->>'format' IS DISTINCT FROM 'automation_delivery_v1' RETURNING id",(identity,version),True):raise ValueError('Template changed elsewhere.')
        from crm_template_cache import invalidate
        invalidate()

    def recent_marketing_hashes(self,hours=16):
        # OS-only marketing receipts, including future campaign/flow dispatches.
        # Admin tests have their own table and legacy test sends are explicitly excluded.
        rows=display_query(self, "SELECT DISTINCT recipient_hash FROM crm_marketing_sends WHERE test_send=false AND status='ACCEPTED' AND provider_email_id IS NOT NULL AND first_submitted_at>=%s",(now()-timedelta(hours=hours),))
        return {r['recipient_hash'] for r in rows}

    def frequency_blocked(self,hashed,hours=16,*,conn=None):
        sql="""SELECT 1 FROM crm_marketing_sends WHERE recipient_hash=%s AND test_send=false
            AND status IN ('ACCEPTED','SUBMITTING','UNCERTAIN') AND first_submitted_at>=%s LIMIT 1"""
        args=(hashed,now()-timedelta(hours=hours))
        return bool(conn.execute(sql,args).fetchone() if conn is not None else self.q(sql,args,True))

    def selected_suppression_state(self,identities,hashes,hours=16):
        """Same eligibility policy, restricted to this selected audience."""
        rows=display_query(self, '''SELECT recipient_hash,shopify_customer_id FROM crm_suppressions WHERE active=true
          AND (recipient_hash=ANY(%s) OR shopify_customer_id=ANY(%s))''',(hashes,identities))
        recent=display_query(self, '''SELECT DISTINCT recipient_hash FROM crm_marketing_sends
          WHERE recipient_hash=ANY(%s) AND test_send=false AND status='ACCEPTED'
          AND provider_email_id IS NOT NULL AND first_submitted_at>=%s''',(hashes,now()-timedelta(hours=hours)))
        return ({r['recipient_hash'] for r in rows},{r['shopify_customer_id'] for r in rows if r['shopify_customer_id']},
                {r['recipient_hash'] for r in recent})

    def manual_suppression(self,user,address,reason='manual_unsubscribe'):
        admin(user)
        if not single_email(address) or reason not in ('manual_unsubscribe','admin_suppression'):raise ValueError('Enter one valid mailbox and suppression reason.')
        from crm_logic import recipient_hash
        self.suppress(recipient_hash(address),None,reason,'manual_support_action:'+str(user.get('id','')),address)
        self.set_state('last_manual_suppression',{'at':now().isoformat(),'actor':str(user.get('id','')),'reason':reason})

    def test_history(self,identity=None):
        where='WHERE t.campaign_id=%s' if identity else ''
        return self.q('SELECT t.*, EXISTS(SELECT 1 FROM crm_delivery_events e WHERE e.test_id=t.id AND e.event_type=\'email.delivered\') AS delivered FROM crm_internal_tests t '+where+' ORDER BY created_at DESC LIMIT 100',(identity,) if identity else ())

    def delivery_report(self,identity=None):
        tests=self.test_history(identity)
        args=(identity,) if identity else ()
        where=' WHERE t.campaign_id=%s' if identity else ''
        events=self.q('SELECT e.event_type,count(DISTINCT e.test_id) AS total FROM crm_delivery_events e JOIN crm_internal_tests t ON t.id=e.test_id'+where+' GROUP BY e.event_type',args)
        totals={r['event_type']:r['total'] for r in events}
        attempted=self.q('SELECT count(*) AS total,count(*) FILTER(WHERE status=\'ACCEPTED\') AS accepted,count(*) FILTER(WHERE status=\'FAILED\') AS failed FROM crm_internal_tests t'+where,args,True)
        return {'tests':tests,'events':totals,'counts':attempted}

    def reconcile_events(self,provider_id):
        return self.reconcile_events_many([provider_id])

    def reconcile_events_many(self,provider_ids,*,early_only=False):
        # Early signed callbacks may predate the accepted response. Associate by stored
        # provider ID only, never provider-supplied campaign/recipient tags.
        provider_ids=sorted(set(provider_ids))
        if not provider_ids:return
        with self.db() as conn:
            # Queue claims can contain different events for the same provider ID.
            # Serialize overlapping groups in a consistent order, including the
            # dispatch receipt's early-event reconciliation path.
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('crm-resend-provider:'||id,0)) FROM (SELECT unnest(%s::text[]) AS id ORDER BY id) ids",(provider_ids,))
            if early_only:
                # Check after acquiring the same locks as the callback worker.
                # Later callbacks will see the already committed send receipts.
                if not conn.execute('SELECT 1 FROM crm_delivery_events WHERE provider_id=ANY(%s) LIMIT 1',(provider_ids,)).fetchone():
                    return
            conn.execute('UPDATE crm_delivery_events e SET test_id=t.id FROM crm_internal_tests t WHERE e.provider_id=ANY(%s) AND t.provider_id=e.provider_id AND e.send_id IS NULL AND e.test_id IS DISTINCT FROM t.id',(provider_ids,))
            conn.execute('UPDATE crm_delivery_events e SET send_id=s.id FROM crm_marketing_sends s WHERE e.provider_id=ANY(%s) AND s.provider_email_id=e.provider_id AND s.test_send=false AND e.test_id IS NULL AND e.send_id IS DISTINCT FROM s.id',(provider_ids,))
            conn.execute('INSERT INTO crm_marketing_events(event_id,provider_email_id,event_type,recipient_hash,occurred_at) SELECT e.event_id,e.provider_id,e.event_type,s.recipient_hash,e.occurred_at FROM crm_delivery_events e JOIN crm_marketing_sends s ON s.id=e.send_id WHERE e.provider_id=ANY(%s) ON CONFLICT DO NOTHING',(provider_ids,))
            rows=conn.execute("SELECT s.recipient_hash,s.shopify_customer_id,e.event_type,e.hard_bounce FROM crm_delivery_events e JOIN crm_marketing_sends s ON s.id=e.send_id WHERE e.provider_id=ANY(%s) AND (e.event_type IN ('email.complained','email.suppressed') OR e.hard_bounce)",(provider_ids,)).fetchall()
            conn.execute("INSERT INTO crm_runtime_state(key,value) VALUES('resend_callback_revision',%s::jsonb) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=clock_timestamp()",(json.dumps({'revision':str(uuid.uuid4())}),))
        changed=False
        for row in rows:
            if self.suppressed(row['shopify_customer_id'],row['recipient_hash']):continue
            reason='spam_complaint' if row['event_type']=='email.complained' else 'suppressed' if row['event_type']=='email.suppressed' else 'hard_bounce'
            self.suppress(row['recipient_hash'],row['shopify_customer_id'],reason,'resend_verified')
            changed=True
        if changed:self.invalidate()
