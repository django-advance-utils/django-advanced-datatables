"""
Playwright tests for resizable_columns: dragging the edge of a column heading. The page has two tables, t1 which
keeps its overall width and t2 which has scrollX and gets wider.
"""
import pytest
from playwright.sync_api import Page

BASE = "http://localhost:8006"

WIDTHS = """id => {
    const s = $('#' + id).DataTable().settings()[0]
    const cells = row => [...row.cells].map(c => c.getBoundingClientRect().width)
    return {
        head: cells(s.nTHead.rows[0]), body: cells(s.nTBody.rows[0]),
        table: s.nTable.getBoundingClientRect().width,
        space: (s.nScrollBody || s.nTableWrapper).clientWidth,
        sort: JSON.stringify($('#' + id).DataTable().order()),
    }
}"""


@pytest.fixture
def tables(page: Page):
    page.set_viewport_size({'width': 1600, 'height': 900})
    page.goto(f"{BASE}/layout/resizable-columns")
    ready(page)
    return page


def ready(page):
    for table_id in ('t1', 't2'):
        page.wait_for_function("id => $('#' + id + ' tbody tr[id]').length > 0", arg=table_id)
    page.wait_for_timeout(200)


def widths(page, table_id):
    return page.evaluate(WIDTHS, table_id)


def handle(page, table_id, column):
    return page.locator(f"#{table_id}_wrapper .dt-column-resizer:not(.dt-scroll-sizing *)").nth(column)


def drag(page, table_id, column, by):
    grip = handle(page, table_id, column)
    grip.scroll_into_view_if_needed()
    box = grip.bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + by / 2, y)
    page.mouse.move(x + by, y)
    page.mouse.up()
    page.wait_for_timeout(100)


def assert_lined_up(state):
    assert state['head'] == pytest.approx(state['body'], abs=1.5)


def test_drag_trades_width_with_the_next_column(tables):
    before = widths(tables, 't1')
    drag(tables, 't1', 1, 40)
    after = widths(tables, 't1')
    assert after['head'][1] == pytest.approx(before['head'][1] + 40, abs=1.5)
    assert after['head'][2] == pytest.approx(before['head'][2] - 40, abs=1.5)
    assert after['head'][0] == pytest.approx(before['head'][0], abs=1.5)
    assert after['table'] == pytest.approx(before['table'], abs=1)
    assert after['sort'] == before['sort']
    assert_lined_up(after)


def test_drag_stops_at_the_narrowest_width(tables):
    before = widths(tables, 't1')
    drag(tables, 't1', 1, -700)
    after = widths(tables, 't1')
    assert after['head'][1] == pytest.approx(30, abs=1.5)
    assert after['table'] == pytest.approx(before['table'], abs=1)
    drag(tables, 't1', 1, 900)
    assert widths(tables, 't1')['head'][2] == pytest.approx(30, abs=1.5)


def test_last_column_has_a_handle_only_when_the_table_scrolls(tables):
    assert not handle(tables, 't1', 3).is_visible()
    assert handle(tables, 't2', 3).is_visible()


@pytest.mark.parametrize('column', [1, 3])
def test_scrolling_table_gets_wider_then_narrower(tables, column):
    before = widths(tables, 't2')
    drag(tables, 't2', column, 200)
    wide = widths(tables, 't2')
    assert wide['head'][column] == pytest.approx(before['head'][column] + 200, abs=2)
    assert wide['table'] == pytest.approx(before['table'] + 200, abs=2)
    assert_lined_up(wide)
    drag(tables, 't2', column, -80)
    after = widths(tables, 't2')
    assert after['head'][column] == pytest.approx(wide['head'][column] - 80, abs=2)
    assert after['table'] == pytest.approx(wide['table'] - 80, abs=2)
    assert_lined_up(after)


def test_scrolling_table_still_fills_its_space(tables):
    drag(tables, 't2', 1, -60)
    after = widths(tables, 't2')
    assert after['table'] >= after['space'] - 1
    assert_lined_up(after)


@pytest.mark.parametrize('table_id', ['t1', 't2'])
def test_widths_survive_draw_and_reload(tables, table_id):
    drag(tables, table_id, 1, 50)
    dragged = widths(tables, table_id)
    tables.evaluate("id => $('#' + id).DataTable().order([1, 'desc']).draw()", table_id)
    assert widths(tables, table_id)['head'] == pytest.approx(dragged['head'], abs=2)
    tables.reload()
    ready(tables)
    after = widths(tables, table_id)
    assert after['head'] == pytest.approx(dragged['head'], abs=2)
    assert_lined_up(after)


def test_widths_follow_the_window(tables):
    drag(tables, 't1', 1, 50)
    before = widths(tables, 't1')
    tables.set_viewport_size({'width': 1300, 'height': 900})
    tables.wait_for_timeout(500)
    after = widths(tables, 't1')
    assert after['table'] < before['table']
    share = [w / before['table'] for w in before['head']]
    assert [w / after['table'] for w in after['head']] == pytest.approx(share, abs=0.01)


@pytest.mark.parametrize('table_id', ['t1', 't2'])
def test_hiding_and_showing_a_column(tables, table_id):
    drag(tables, table_id, 1, 50)
    dragged = widths(tables, table_id)
    show = "([id, on]) => $('#' + id).DataTable().column(2).visible(on)"
    tables.evaluate(show, [table_id, False])
    hidden = widths(tables, table_id)
    assert len(hidden['head']) == 3
    assert_lined_up(hidden)
    assert hidden['table'] >= hidden['space'] - 2
    tables.evaluate(show, [table_id, True])
    assert widths(tables, table_id)['head'] == pytest.approx(dragged['head'], abs=2)


@pytest.mark.parametrize('table_id', ['t1', 't2'])
def test_double_click_goes_back_to_automatic(tables, table_id):
    before = widths(tables, table_id)
    drag(tables, table_id, 1, 50)
    handle(tables, table_id, 1).dblclick()
    tables.wait_for_timeout(200)
    after = widths(tables, table_id)
    assert after['head'] == pytest.approx(before['head'], abs=2)
    assert after['sort'] == before['sort']
    assert tables.locator(f'#{table_id}_wrapper .dt-columns-resized').count() == 0
    tables.reload()
    ready(tables)
    assert widths(tables, table_id)['head'] == pytest.approx(before['head'], abs=2)


def test_double_click_in_a_box_that_grows_with_the_table(tables):
    tables.add_style_tag(content='.d-flex > .w-100 {min-width: auto !important}')
    tables.wait_for_timeout(200)
    before = widths(tables, 't2')
    drag(tables, 't2', 1, 50)
    handle(tables, 't2', 1).dblclick()
    tables.wait_for_timeout(300)
    assert widths(tables, 't2')['head'] == pytest.approx(before['head'], abs=2)


def test_heading_still_sorts(tables):
    before = widths(tables, 't1')['sort']
    tables.locator('#t1 thead .dt-column-title').nth(1).click()
    assert widths(tables, 't1')['sort'] != before


def test_destroy_takes_the_handles_away(tables):
    drag(tables, 't2', 1, 50)
    tables.evaluate("$('#t2').DataTable().destroy()")
    assert tables.locator('#t2 .dt-column-resizer, #t2.dt-columns-resized').count() == 0
