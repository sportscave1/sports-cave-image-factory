"""Journal links are drawn only from the selected Shopify edition."""
import html
import re

import pytest

from seo_sales_links import linked_body
from seo_sales_queue import label
from seo_sales_shopify import BLOG, LINK_PRODUCT, PRODUCT, Review, article_input, verify


def edition(*groups):
    return dict(title='Legends Never Die – Kobe vs Jordan Wall Art', handle='legends',
                tags=['SC_SUBJECT_KOBE_BRYANT', 'SC_SUBJECT_MICHAEL_JORDAN', 'SC_TEAM_CHICAGO_BULLS'],
                collections={'nodes': [dict(title=t, handle=h) for t,h,live in groups if live]})


def test_only_existing_words_survive_escaping_and_repeated_mentions():
    product = edition(('NBA Wall Art', 'nba', True), ('New Sports Wall Art', 'new-products', True))
    paragraphs = ["Kobe & Jordan’s NBA rivalry. Basketball, NBA, new sports.", "Legends Never Die. Legends Never Die!"]
    body = linked_body(paragraphs, product)
    assert '<a href="/collections/nba">Basketball</a>' in body
    assert '<a href="/products/legends">Legends Never Die</a>' in body
    assert body.count('<a ') == 2
    assert [html.unescape(re.sub('<[^>]*>', '', p)) for p in re.findall('<p>(.*?)</p>', body)] == paragraphs


def test_only_final_lookup_filters_memberships_to_the_online_store():
    assert 'collections(first:50, query:"published_status:published")' in LINK_PRODUCT
    assert 'publishedOnPublication' not in LINK_PRODUCT
    assert 'collections(first:10)' in PRODUCT


def test_athlete_and_team_links_require_actual_membership_and_visibility():
    club = ('Chicago Bulls Wall Art', 'bulls', True)
    copy = ['The Chicago Bulls. Kobe Bryant’s turn.', 'Legends Never Die.']
    assert '/collections/bulls' in linked_body(copy, edition(club))
    assert '/collections/kobe-bryant-wall-art' in linked_body(copy, edition(
        ('Kobe Bryant Wall Art', 'kobe-bryant-wall-art', True)))
    assert '/collections/' not in linked_body(copy, edition(
        ('Kobe Bryant Wall Art', 'kobe-bryant-wall-art', False),
        ('Chicago Bulls', '../bad', True)))


def test_no_guessing_or_partial_words():
    product = edition(('NBA Wall Art', 'nba', True), ('Popular', 'popular', True))
    assert linked_body(["Popular Jordanian prints & WNBA."], product) == '<p>Popular Jordanian prints &amp; WNBA.</p>'


def test_names_do_not_overlap():
    product = edition(('Michael Jordan Wall Art', 'michael-jordan-wall-art', True))
    assert linked_body(['Kobe vs Jordan.'], product) == '<p><a href="/products/legends">Kobe vs Jordan</a>.</p>'
    assert linked_body(['Kobe and Jordan.'], product) == (
        '<p><a href="/products/legends">Kobe</a> and <a href="/collections/michael-jordan-wall-art">Jordan</a>.</p>')
    assert linked_body(['Legends Never Die. Jordan.'], product).endswith(
        '<a href="/collections/michael-jordan-wall-art">Jordan</a>.</p>')


def test_preexisting_jobs_never_publish_and_visibility_must_match():
    copy = dict(headline='Headline', story=['First.', 'Second.'], tags=['NBA'], seo_title='Title',
                description='Description', alt='Alt')
    job = dict(id='legacy', handle='legacy', gid='item', copy=copy, step='done')
    row = dict(id='gid://shopify/Article/7', handle='legacy', blog={'id': BLOG}, isPublished=False,
               publishedAt=None, templateSuffix='sc-edition', receipt={'value':'legacy'}, product={'value':'item'})
    assert not article_input(job, 'https://example.invalid', edition())['isPublished']
    assert verify(job, row).endswith('/7') and label(job) == 'Draft ready'
    with pytest.raises(Review):
        verify(dict(job, publish=True), row)
    with pytest.raises(Review):
        verify(job, dict(row, isPublished=True, publishedAt='2026-12-22'))
