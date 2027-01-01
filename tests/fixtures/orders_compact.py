"""Orders UI with synthetic units and no production backend or action writes."""
import ast
from pathlib import Path
from html import escape
import orders_prodigi_grid as grid
from unittest.mock import patch
import streamlit as st
import orders_page as orders

st.set_page_config(layout='wide')
# Exercise the actual shared styling without importing the running application.
tree=ast.parse(Path('app.py').read_text(encoding='utf-8'))
style=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='inject_styles')
style_globals={**globals(),'__file__':str(Path('app.py').resolve())}
exec(compile(ast.Module(body=[style],type_ignores=[]),'app.py','exec'),style_globals)
style_globals['inject_styles']()
st.html('<style>.fixture-nav{position:fixed;top:0;left:0;width:100%;height:64px;background:#111;color:white;z-index:10000;padding:18px 24px;box-sizing:border-box}header[data-testid="stHeader"]{display:none}</style><div class="fixture-nav">Sports Cave OS · Orders fixture</div>')
rows=[dict(order=f'#SC{3000+i}',shopify_order_id=str(3000+i),shopify_line_item_id=str(6000+i),
           edition_order_id=str(30000+i*2+u),allocation_index=u,edition_number=i+u,edition_total=100,customer=f'Collector {i}',
           product=f'Artwork {i}',variant='Black / 60 x 90 cm',shipping='Standard',
           processed_at='2026-10-08T10:00:00Z',prodigi_status='Complete' if i%3==0 else '',
           certificate_pdf_url='https://example.test/certificate.pdf')
      for i in range(50) for u in range(1,3 if i<12 else 2)]
def read(search='',limit=50,*,actor=None):
    selected=orders._filter_rows(rows,search) if search else rows
    # Supply the page shape used by the current component, without starting
    # the production reader, requesting proofs or running provider actions.
    raw = [orders._normalise_row(r) for r in selected[:50]]
    display = orders._display_rows(raw,normalised=True,resources=({},{}))
    payload = grid.payload_rows(raw,display,{},allowed=False,inbox_flags={})
    info = dict(page=0,page_size=50,filter='all',has_next=len(selected)>50,
                total=len(selected),counts=None,orders=None,cursor='fixture',
                next_cursor='next' if len(selected)>50 else None,previous_cursor=None)
    return dict(rows=selected,source='fixture',order_count=50,search=search,
                paging=dict(rows=payload,page_info=info,version='fixture-'+search))

with patch.object(orders,'_configured_supabase_backend',return_value=None), patch.object(orders,'_read_orders_snapshot',side_effect=read):
    orders.render_page()
st.html(f'<span id="orders-fixture-state" style="display:none" data-count="{len(st.session_state.get(orders.ROWS_KEY,[]))}" data-query="{escape(st.session_state.get(orders.LOADED_QUERY_KEY,""),quote=True)}"></span>')
