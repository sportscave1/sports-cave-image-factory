"""Known pre-transfer acknowledgement failures; these grant no Save authority."""

ACK_UNAVAILABLE = 'Execution acknowledgement temporarily unavailable. The saved handoff will be retried.'
ACK_UNAVAILABLE_CODE = 'EXECUTION_UNAVAILABLE'
TRANSIENT_ACK_ERRORS = frozenset({ACK_UNAVAILABLE} | {
    f'Execution acknowledgement returned HTTP {status}.'
    for status in (408, 429, 500, 502, 503, 504)
})


class AcknowledgementUnavailable(ValueError):
    """Execution admission failed before transfer and the empty draft is unchanged."""


def transient_artwork_ack(receipt):
    return (receipt.get('lease_required') is True and receipt.get('started') is False
        and not receipt.get('verified') and receipt.get('last_stage') == 'download'
        and (receipt.get('client_error_code') == ACK_UNAVAILABLE_CODE
             or (not receipt.get('client_error_code') and receipt.get('client_error') in TRANSIENT_ACK_ERRORS))
        and receipt.get('readback_changed_fields') == [])
