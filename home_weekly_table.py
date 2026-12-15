"""Read-only weekly tables without loading the interactive grid on every visit."""
from html import escape

_STYLE = """
<style>
.sc-weekly-list {overflow:auto;border:1px solid rgba(128,114,82,.25);border-radius:10px;
    font-size:.86rem;line-height:1.4;font-variant-numeric:tabular-nums}
.sc-weekly-list table {border-collapse:separate;border-spacing:0;width:100%;text-align:left}
.sc-weekly-list th,.sc-weekly-list td {padding:.45rem .7rem;border:0;white-space:nowrap}
.sc-weekly-list thead th {position:sticky;top:0;background:var(--background-color,#fff);
    border-bottom:2px solid #bc963c;font-weight:600}
.sc-weekly-list tbody tr:nth-child(even) {background:rgba(185,150,75,.05)}
.sc-weekly-list tbody tr:hover {background:rgba(185,150,75,.12)}
.sc-weekly-list td {max-width:34rem;white-space:normal;overflow-wrap:anywhere;min-width:6rem}
.sc-weekly-list td:first-child {white-space:nowrap}
</style>
"""

def render_table(st, rows, *, interactive, key, height):
    if interactive:
        st.dataframe(rows, hide_index=True, width="stretch", height=height,
                     row_height=34, key=key)
        return
    team = key == 'home-weekly-team-summary'
    label = 'Team summary' if team else 'Completed work'
    kind = 'team' if team else 'completed'
    columns = tuple(rows[0])
    headers = ''.join(f'<th scope="col">{escape(title)}</th>' for title in columns)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(row[col]))}</td>' for col in columns)
                   + '</tr>' for row in rows)
    st.html(f'{_STYLE}<div class="sc-weekly-list sc-weekly-{kind}" tabindex="0" '
            f'role="region" aria-label="{label}" style="max-height:{height}px">'
            f'<table aria-label="{label}"><thead><tr>{headers}</tr></thead>'
            f'<tbody>{body}</tbody></table></div>')
