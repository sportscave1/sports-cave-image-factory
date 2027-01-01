"""Explicit administrator numbering changes; never mutate historical allocations."""
import re

import supabase_backend as backend
import edition_versions

SIGNATURE='public.override_edition_cursor(text,uuid,integer,integer,uuid,uuid,integer,integer)'


RESERVATION_SIGNATURE = (
    'public.save_edition_reservations(text,uuid,uuid,integer,integer,integer,integer,'
    'integer[],integer[],integer[],uuid,uuid)'
)


class ReservationInputError(ValueError):
    pass


def parse_reserved(value, limit):
    if value is None or not str(value).strip():
        return []
    numbers = []
    for token in str(value).split(','):
        token = token.strip()
        if not re.fullmatch('[0-9]{1,3}', token) or not 1 <= int(token) <= limit:
            raise ReservationInputError(f'Enter numbers from 001 to {limit:03d}, separated by commas.')
        if int(token) in numbers:
            raise ReservationInputError(f'Number {int(token):03d} appears twice.')
        numbers.append(int(token))
    return sorted(numbers)


def format_numbers(numbers):
    return ', '.join(f'{number:03d}' for number in sorted(numbers or []))


class SchemaUnavailable(RuntimeError):pass


def schema_issues(cur):
    cur.execute('SELECT to_regprocedure(%s) IS NOT NULL AND to_regprocedure(%s) IS NOT NULL AS signature',
                (SIGNATURE, RESERVATION_SIGNATURE))
    return [] if (cur.fetchone() or {}).get('signature') else ['Edition Ops database upgrade required. Run the reviewed edition migration chain before saving. Your edits have been retained.']


def require_schema():
    with backend.connect() as conn, conn.cursor() as cur:
        issues=schema_issues(cur)
    if issues:raise SchemaUnavailable(issues[0])


def save(handle, *, run_id, expected_next, next_number, request_id, actor_id, acknowledged=False,expected_limit=None,edition_limit=None):
    with backend.connect() as conn, conn.cursor() as cur:
        if expected_limit is None:
            cur.execute('SELECT edition_total FROM edition_products WHERE shopify_handle=%s',(handle,))
            expected_limit=cur.fetchone()['edition_total']
        cur.execute('SELECT public.override_edition_cursor(%s::text,%s::uuid,%s::integer,%s::integer,%s::uuid,%s::uuid,%s::integer,%s::integer) AS result',
                    (handle, run_id, expected_next, next_number, request_id, actor_id, expected_limit,edition_limit if edition_limit is not None else expected_limit))
        result = cur.fetchone()['result']
    _kick(handle)
    return result


def save_reservations(row, original, request_id, actor_id, *, release=(), issue=()):
    limit = row['edition_total']
    held = parse_reserved(row.get('reserved'), limit)
    old = parse_reserved(original.get('reserved'), original['edition_total'])
    if set(old) - set(held) != set(release) | set(issue):
        raise ReservationInputError('Select this product and use Manage holds to release or issue a saved number.')
    with backend.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT public.save_edition_reservations(
                %s,%s::uuid,%s::uuid,%s,%s,%s,%s,%s::integer[],%s::integer[],%s::integer[],%s::uuid,%s::uuid
            ) AS result""", (
                original['handle'], original['edition_run_id'], original.get('reservation_revision'),
                original['edition_next_number'], original['edition_total'], row['edition_next_number'],
                limit, held, list(release), list(issue), request_id, actor_id))
        result = cur.fetchone()['result']
    _kick(original['handle'])
    return {
        'reserved': format_numbers(result['held']),
        'manually_issued': format_numbers(result['issued']),
        'reservation_revision': result['revision'],
        'edition_next_number': result['next'],
        'edition_total': limit,
        'edition_sold_count': result['sold'],
        'current_run_sold_count': result['sold'],
        'edition_remaining': result['remaining'],
        'remaining': result['remaining'],
        'run_status': result['status'],
        'edition_enabled': result['status'] == 'active',
    }


def _kick(handle):
    # Durable Pending state is committed before this in-process accelerator.
    try:edition_versions.kick(handle)
    except Exception:
        # The database job is durable. Accelerator failure must not lose a
        # confirmed save or cause a new request identity on retry.
        import logging
        logging.getLogger(__name__).exception('Edition sync accelerator unavailable')
