"""Pure local campaign search and reporting defaults; no metric transformations."""
from calendar import monthrange
from difflib import SequenceMatcher
from functools import lru_cache
import re
import unicodedata


def reporting_default(today):
    return today.replace(year=today.year-1, day=min(today.day, monthrange(today.year-1, today.month)[1])), today


@lru_cache(maxsize=4096)
def normalized(value):
    value = unicodedata.normalize('NFKD', value.casefold())
    return ' '.join(re.findall(r'[^\W_]+', ''.join(c for c in value if not unicodedata.combining(c))))


def search_campaigns(campaigns, query):
    query = normalized(str(query or ''))
    if not query:
        return list(campaigns)
    tokens = query.split()
    # Campaigns repeat market, sport and player words. Keep reuse local to this
    # search so account changes and edits need no invalidation; bound memory for
    # catalogues with many unique names. Preserve SequenceMatcher's argument order.
    matchers = {token: SequenceMatcher(None, token) for token in tokens}
    @lru_cache(maxsize=4096)
    def similarity(token, word):
        matcher = matchers[token]
        matcher.set_seq2(word)
        return matcher.ratio()

    ranked = []
    for index, row in enumerate(campaigns):
        # A unique vocabulary gains nothing from caching. After a small sample
        # with no reuse, avoid miss/eviction overhead for the rest of this call.
        if index == 32 and similarity.cache_info().hits == 0:
            similarity = similarity.__wrapped__
        title = normalized(str(row.get('campaign_name') or row.get('campaign_id') or ''))
        words = title.split()
        exact = sum(token in words for token in tokens)
        partial = sum(any(word.startswith(token) for word in words) for token in tokens)
        similarities = [max((similarity(token, word) for word in words), default=0) for token in tokens]
        fuzzy = sum(similarities)/len(tokens)
        if title == query: tier = 6
        elif exact == len(tokens): tier = 5
        elif title.startswith(query): tier = 4
        elif query in title: tier = 3
        elif partial == len(tokens): tier = 2
        elif exact or partial or (fuzzy >= .65 and min(similarities) >= .5): tier = 1
        else: continue
        ranked.append(((tier, exact/len(tokens), partial/len(tokens), fuzzy, SequenceMatcher(None,query,title).ratio(), -index), row))
    return [row for _, row in sorted(ranked, key=lambda item:item[0], reverse=True)[:5]]
