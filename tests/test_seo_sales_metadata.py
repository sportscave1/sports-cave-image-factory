"""New Journal metadata, tested with synthetic products and no live writes."""
import json

import pytest

from seo_sales_blog import Review, parse_copy
from seo_sales_metadata import clean_handle, journal_tags, search_description
import seo_sales_shopify as shop


PRODUCT = dict(id='gid://shopify/Product/12', title='Last Over – Sam Green Wall Art', handle='last-over',
               tags=['Sam Green', 'City Eleven', 'Cricket', 'Last Over', 'Framed Sports Art',
                     'SC_TEAM_CITY_ELEVEN', 'SC_SUBJECT_SAM_GREEN', 'SC_LEAGUE_TEST',
                     'SC_THEME_FAREWELL', 'SC_EVENT_FINAL', 'SC_YEAR_2006', 'SC_FORMAT_SINGLE',
                     'sc-upload-abc', 'sc-edition-limit-100', 'SC_INTERNAL_TEST', 'Best Sellers'],
               collections={'nodes': [{'title': 'Cricket Wall Art', 'handle': 'cricket'}]})
COPY = dict(slug='one-last-over', tags=['Cricket', 'Sam Green'], room=1,
            headline='One last over', seo_title='The final over', alt='Framed Last Over print',
            description='The afternoon Sam Green said goodbye to the crowd.',
            meta_description='Remember Sam Green’s final spell with Last Over, framed cricket wall art for the fans who watched it unfold.',
            story=['Sam Green ran in for one last over and the crowd fell silent.',
                   'Last Over brings that afternoon back to the people who watched every ball.'])


def job():
    return dict(id='f'*32, copy=COPY, product=PRODUCT['title'], product_handle=PRODUCT['handle'],
                handle=COPY['slug'], publish=True, gid=PRODUCT['id'], file='image')


@pytest.mark.parametrize('slug,expected', [
    ('one-last-over', 'one-last-over'), ('one-last-over-7f5320d1', 'one-last-over'),
    ('one-last-over-2', 'one-last-over'), ('700th-test-wicket', '700th-test-wicket'),
    ('final-2006', 'final-2006-wall-art'), ('formula-1-wall-art', 'formula-1-wall-art')])
def test_clean_handle(slug, expected):
    assert clean_handle(slug) == expected


def test_classification_and_search_description_do_not_change_story_or_summary():
    data = dict(job(), copy=parse_copy(json.dumps(COPY)))
    article = shop.article_input(data, 'original.webp', PRODUCT)
    assert article['summary'] == COPY['description']
    assert article['image'] == {'url': 'original.webp', 'altText': COPY['alt']}
    assert next(m['value'] for m in article['metafields'] if m['key'] == 'description_tag') == COPY['meta_description']
    assert '/products/last-over' in article['body'] and 'framed cricket wall art' not in article['body']
    assert set(article['tags']) == {'Cricket', 'Sam Green', 'City Eleven', 'Last Over', 'Framed Sports Art',
                                    'Cricket Wall Art', 'SC_SPORT_CRICKET', 'SC_TEAM_CITY_ELEVEN',
                                    'SC_SUBJECT_SAM_GREEN', 'SC_LEAGUE_TEST', 'SC_THEME_FAREWELL',
                                    'SC_EVENT_FINAL', 'SC_YEAR_2006', 'SC_FORMAT_SINGLE'}
    assert journal_tags(['cricket', 'Cricket', 'sc-companion-ready-test', 'SC_TEAM_UNKNOWN'],
                        PRODUCT).count('cricket') == 1
    assert 'SC_TEAM_UNKNOWN' not in journal_tags(['SC_TEAM_UNKNOWN'], PRODUCT)


def test_overlong_search_copy_falls_back_without_clipping_or_blocking_publication():
    copy = parse_copy(json.dumps(dict(COPY, meta_description='Some extra words. ' * 10)))
    assert search_description(copy, PRODUCT) == 'One last over — Last Over – Sam Green Wall Art'
    assert search_description(COPY, PRODUCT) == COPY['meta_description']


def test_taken_handle_and_lost_response_only_check_reserved_url(monkeypatch):
    task = job()
    issued, reserved = [], []
    taken = dict(handle=task['handle'], blog={'id': shop.BLOG}, receipt={'value': 'another job'})
    articles = [taken]

    def gql(query, **params):
        if query == shop.FIND:
            return {'articles': {'nodes': [a for a in articles if params['q'].endswith('handle:' + a['handle'])]}}
        if query == shop.READY:
            return {'node': {'fileStatus': 'READY', 'image': {'url': 'hero.webp'}}}
        assert query == shop.CREATE
        issued.append(params['article'])
        raise TimeoutError

    def reserve():
        task['reserved'] = True
        reserved.append(task['handle'])

    monkeypatch.setattr(shop, 'gql', gql)
    monkeypatch.setattr(shop, 'listing', lambda *args, **kwargs: PRODUCT)
    with pytest.raises(TimeoutError):
        shop.save(task, reserve)
    assert reserved == ['one-last-over-sam-green-wall-art']
    articles.clear()
    with pytest.raises(Review, match='Awaiting'):
        shop.save(task, reserve)
    articles.append(dict(id='gid://shopify/Article/5', handle=reserved[0], blog={'id': shop.BLOG},
                         receipt={'value': task['id']}, product={'value': PRODUCT['id']},
                         templateSuffix='sc-edition', isPublished=True, publishedAt='2026-01-01'))
    assert shop.save(task, reserve).endswith('/articles/5')
    assert len(issued) == len(reserved) == 1
