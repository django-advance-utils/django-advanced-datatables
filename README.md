[![PyPI version](https://img.shields.io/pypi/v/django-advanced-datatables)](https://pypi.org/project/django-advanced-datatables/)

# django-advanced-datatables

The [django-advance-utils](https://github.com/django-advance-utils) line of Ian Jones's
[django-filtered-datatables](https://github.com/jonesim/django-datatables), forked so that releases can be
cut as the downstream libraries and django-advanced-report-builder need them. The Python package
is still `django_datatables`, so existing imports and `INSTALLED_APPS` entries do not change; only the
pip name does. It depends on [ajax-advanced-helpers](https://github.com/django-advance-utils/ajax-advanced-helpers),
[django-advanced-menus](https://github.com/django-advance-utils/django-advanced-menus) and
[django-advanced-modals](https://github.com/django-advance-utils/django-advanced-modals).

A Django library for building interactive data tables powered by [DataTables.js](https://datatables.net/), with server-side processing, dynamic JavaScript filters, inline editing, and a rich plugin system.

Define your tables in Python using Django models and ORM queries -- columns, filters, sorting, annotations, and rendering are all configured from your views, with minimal JavaScript required.

## Features

- **20+ column types** -- dates, currency, booleans, links, many-to-many, choice fields, lambdas, and more
- **AJAX and non-AJAX modes** -- load data dynamically or render inline
- **JavaScript filters** -- pivot, tag, select2, date range, and text search filters
- **Modal filter dialogs** -- form-based filtering with crispy-forms support
- **Inline editing** -- edit cells directly in the table with select2 dropdowns or text inputs
- **Row selection** -- checkbox-based row selection with bulk actions
- **Plugins** -- column totals, conditional row colouring, drag-and-drop reordering, save/restore filter state
- **Data export** -- Excel (.xlsx) download and clipboard copy
- **Client-side rendering** -- render functions for badges, links, conditional formatting, and lookups
- **Django ORM integration** -- annotations, aggregations, foreign key traversal, callable model methods
- **Model-defined columns** -- configure columns directly on your Django models via an inner `Datatable` class
- **Multiple tables per view** -- display several tables on a single page
- **Spreadsheet mode** -- JSpreadsheet integration for spreadsheet-like editing
- **Form widgets** -- `DataTableWidget` and `DataTableReorderWidget` for use in Django forms
- **Mobile responsive** -- automatic device detection with per-device column visibility
- **Redis caching** -- optional cache layer with signal-based invalidation

## Installation

```bash
pip install django-advanced-datatables
```

Add to your `INSTALLED_APPS`:

```python
INSTALLED_APPS = [
    # ...
    'django_datatables',
    'ajax_helpers',
    # ...
]
```

Include the required JavaScript and CSS in your base template. The library depends on DataTables.js, jQuery, and Bootstrap.

## Quick Start

### 1. Define a view

```python
from django_datatables.datatables import DatatableView

class CompanyList(DatatableView):
    model = Company

    @staticmethod
    def setup_table(table):
        table.add_columns(
            'id',
            'name',
            'dissolved',
        )
```

### 2. Wire up the URL

```python
urlpatterns = [
    path('companies/', CompanyList.as_view(), name='company-list'),
]
```

### 3. Use the template

The default template renders a complete DataTables table. You can override it via `template_name` on your view.

## Usage

### Adding Columns

Columns can be added in several ways:

```python
def setup_table(table):
    table.add_columns(
        'name',                                          # model field name
        ('id', {'title': 'ID', 'width': '30px'}),       # tuple with options
        DateColumn('date_entered', column_name='Date'),  # column class instance
        'company__name',                                 # foreign key traversal
        'Tags',                                          # model-defined column
    )
```

**String prefix syntax** for quick column options:
- `.field` -- hidden column (still available for filtering/rendering)
- `_field` -- calculated column (not from the database)
- `$field` -- secure column (hidden from client source)

### Column Types

| Column | Purpose |
|--------|---------|
| `DatatableColumn` | Standard column with customisable `row_result` and `col_setup` |
| `DateColumn` | Formats dates (dd/mm/yyyy) |
| `DateTimeColumn` | Formats datetimes |
| `ChoiceColumn` | Maps integer choices to display labels |
| `CurrencyColumn` | Currency formatting |
| `BooleanColumn` | Boolean display |
| `ColumnLink` | Clickable link using Django URL names |
| `ManyToManyColumn` | Displays many-to-many relationships |
| `CallableColumn` | Calls a model method |
| `LambdaColumn` | Processes values with a lambda function |
| `SelectColumn` | Row selection checkboxes |
| `TextFieldColumn` | Long text with truncation |

### Model-Defined Columns

Configure columns directly on your models:

```python
class Company(models.Model):
    name = models.CharField(max_length=80)

    class Datatable(DatatableModel):
        # Annotation-based column
        people = {'annotations': {'people': Count('person__id')}}

        # Link column
        collink_1 = ColumnLink(title='View', field=['id', 'name'], url_name='company-detail')

        # Column list (renders multiple fields as a group)
        company_list = ['id', 'name']

        # Custom column class
        class ModelIdColumn(DatatableColumn):
            def col_setup(self):
                self.field = 'id'
                self.title = 'Custom ID'
```

These columns can then be referenced by name in `add_columns()`:

```python
table.add_columns('id', 'name', 'people', 'collink_1', 'ModelIdColumn')
```

### Filters

```python
def setup_table(table):
    table.add_columns('id', 'name', 'company__name', 'Tags')

    # JavaScript filters
    table.add_js_filters('tag', 'Tags')                    # tag filter
    table.add_js_filters('select2', 'company__name')       # select2 dropdown
    table.add_js_filters('totals', 'id')                   # totals/count filter
    table.add_js_filters('date', 'date_entered')           # date range
    table.add_js_filters('expand', 'level', id_column='id')  # tree expand

    # ORM-level filters
    table.filter = {'company__id': 1}
    table.exclude = {'dissolved': True}
```

#### Modal Filter (form-based)

```python
from django_datatables.modal_filter.mixins import DatatableFilterMixin, DatatableFilterField

class CompanyList(DatatableFilterMixin, DatatableView):
    model = Company
    filter_fields = [
        DatatableFilterField('Company Name', CharField(required=False), datatable_field='name__contains'),
        DatatableFilterField('Tags', FilterModelMultipleChoiceField(queryset=Tags.objects.all()), datatable_field='tags__in'),
    ]
```

### Sorting

```python
table.sort('name')           # ascending
table.sort('-name')          # descending
table.sort('name', '-id')   # multi-column
```

### Column Search

Per-column search boxes appear below the header by default. Customise them:

```python
table.add_columns(
    ColumnBase(column_name='status', field='dissolved',
               col_search_select=[['true', 'Dissolved'], ['false', 'Active']]),
    ColumnBase(column_name='order', field='order', no_col_search=True),
)
table.table_options['no_col_search'] = True  # disable all column search
```

### Client-Side Rendering

Render functions transform cell data in the browser without extra server round-trips:

```python
from django_datatables.helpers import render_replace, row_button

table.add_columns(
    # Badge rendering
    ColumnBase(column_name='people', field='people', render=[
        render_replace(column='people', html='<span class="badge badge-primary">%1%</span>'),
    ]),

    # Row action button
    ColumnBase(column_name='action', render=[row_button('delete', 'Delete')]),

    # Lookup-based rendering
    ('id', {'title': 'Status', 'render': [
        {'function': 'ReplaceLookup', 'html': '%1%', 'var': '%1%'}
    ], 'lookup': [[1, 'Active'], [2, 'Inactive']]}),
)
```

Available render functions: `Replace`, `ReplaceLookup`, `Html`, `MergeArray`, `ValueInColumn`.

### Plugins

```python
from django_datatables.plugins.colour_rows import ColourRows
from django_datatables.plugins.column_totals import ColumnTotals
from django_datatables.plugins.reorder import Reorder

# Conditional row colouring
table.add_plugin(ColourRows, [
    {'column': 'status', 'values': {'overdue': 'table-danger', 'pending': 'table-warning'}}
])

# Column totals in footer
table.add_plugin(ColumnTotals, {
    'amount': {'sum': True},
    'id': {'text': 'Total', 'css_class': 'text-danger'},
    'percentage': {'sum': 'percentage', 'numerator': 'vans', 'denominator': 'total', 'decimal_places': 1},
})

# Drag-and-drop row reordering
table.add_plugin(Reorder)
```

### Inline Editing

```python
def setup_table(table):
    table.edit_fields = ['first_name', 'title']
    table.edit_options = {'company__name': {'select2': True}}
```

The view's `row_edit` saves an edited cell only in a column listed in `edit_fields`, and only on a row the page's table is drawn from -- the view's `get_table_query`, with the table's filters, exclude and `view_filter` -- since the column and the row both arrive from the page. Any other column is refused (403), and any other row is not found (404). `row_refresh` answers `null` for a row outside them. Both still name a row by a numeric id (`'i'` and digits), as before, so on a table keyed by text or a UUID an edit is not found and a refresh answers `null`.

A column edited with a select -- a `ChoiceColumn`, or a foreign key such as `company__name` -- saves only a value its select offers: one of the column's choices, or one of the rows the select lists. The page sends the cell back as `[value, text]`, with the value as its option carries it (text, and `''` for a `None` choice). It is matched to one of the select's options -- an option inside a group included, though not a group's label -- and that option's own value is saved. A value no option has, or a cell that is not such a pair, is refused (400, `BadRequest`) and nothing is saved.

The options are the ones `dropdown_edit` drew the select with, in any form Django's `Select` takes (pairs, groups, a mapping, a `Choices` class or a callable). A column that narrows its select by calling `dropdown_edit` with fewer choices narrows what an edit may save with it. A column that draws no select with `dropdown_edit` offers nothing, so every edit to it is refused: one made without its table, or not listed in `edit_fields` when it was made, and -- new in 2.1.4 -- a subclass that draws its own select in its own `setup_edit`, or overrides `dropdown_edit` without calling `super().dropdown_edit()`. Such a subclass sets `edit_choices` to the `(value, text)` choices its select offers.

An input a column draws in each row posts to the view's `row_column` (`django_datatables.b_r`), which hands the post to the column's own `row_column`. The table, the column and the row are checked first, and the column is not called for any of these, which are not found (404):

- an unknown table, a column the table does not have, or a column with no `row_column` of its own;
- a row outside the rows the page's table is drawn from: its `table_data` when it has some, otherwise the view's `get_table_query`, with the table's filters, exclude and `view_filter`.

The row is named by `row_no`: `'i'` and the row's id column value, read as the model's key field reads it, so numeric, text and UUID keys all work in `row_column`. While the table escapes its cells, the page builds the row's id from the escaped id cell, so a text key is unescaped before it is read. A table with no id column gives its rows no id, so a post from it names no row and is not found. When `row_data` is posted, its id cell must name the same row. Its other cells come from the page as they are, so a column should read anything else it acts on from the row itself.

### Row Actions (AJAX Commands)

Handle row-level actions from buttons:

```python
class MyView(DatatableView):
    ajax_commands = ['row']

    def row_delete(self, **kwargs):
        return self.command_response('delete_row', row_no=kwargs['row_no'], table_id=kwargs['table_id'])

    def row_toggle_tag(self, **kwargs):
        row_data = json.loads(kwargs['row_data'])
        # ... process action ...
        table = self.tables[kwargs['table_id']]
        return table.refresh_row(self.request, kwargs['row_no'])
```

### Refreshing Many Rows

`table.refresh_rows(request, row_ids)` answers with one `refresh_rows` command carrying every row
asked for, read in one query and keyed by row id (`'i<id>'`); the page repaints them and redraws
once. A row gone, or filtered out of the table since, is left out. The table's own filter still
applies, whether a dict or a `Q`.

```python
return table.refresh_rows(self.request, ['i12', 'i15', 'i19'])
```

From the page, `{function: 'refresh_rows', table_id: 'people', row_nos: ['i12', 'i15']}` with no
`rows` asks the view for them: `DatatableView.row_refresh_many` answers it, given
`ajax_commands = ['row']`.

### Data Export

```python
from django_datatables.downloads.excel_download import ExcelDownload
from django_datatables.downloads.clipboard import ClipboardCopy

class MyView(ExcelDownload, ClipboardCopy, DatatableView):
    model = MyModel

    def setup_menu(self):
        self.add_menu('menu', 'buttons').add_items(
            self.download_menu_item(),
            self.clipboard_menu_item(),
        )
        super().setup_menu()
```

### Multiple Tables Per View

```python
class TwoTableView(DatatableView):
    template_name = 'two_tables.html'

    def add_tables(self):
        self.add_table('t1', model=Company)
        self.add_table('t2', model=Person)

    @staticmethod
    def setup_t1(table):
        table.add_columns('id', 'name')

    @staticmethod
    def setup_t2(table):
        table.add_columns('id', 'first_name')
```

### Non-Model Data

Load data from any source (JSON files, APIs, etc.):

```python
class JsonTableView(DatatableView):

    @staticmethod
    def setup_table(table):
        table.add_columns(
            ColumnBase(column_name='field1'),
            ColumnBase(column_name='field2'),
        )

    @staticmethod
    def get_table_query(table, **kwargs):
        with open('data.json') as f:
            return json.load(f)
```

### Custom Column Classes

```python
from django_datatables.columns import DatatableColumn

class FullName(DatatableColumn):
    def col_setup(self):
        self.field = ['first_name', 'surname']

    def row_result(self, data_dict, _page_results):
        return f'{data_dict["first_name"]} {data_dict["surname"]}'
```

### Escaping Cells

DataTables writes every cell into the page as HTML, and a column hands it what it read as it is stored. So a
name somebody typed with a tag in it runs in the browser of everyone who opens the table, unless its column
escapes it. Turn on escaping for every cell instead:

```python
# settings.py
DATATABLES_ESCAPE_CELLS = True
```

Each cell is then escaped on its way to the page, unless the code that built it marked it safe. `format_html`,
`mark_safe` and `escape` all return a `SafeString`, so markup a column builds round a name keeps working, and
the name in it stays escaped:

```python
from django.utils.html import format_html

class StatusColumn(DatatableColumn):
    def row_result(self, data, _page_data):
        return format_html('<span class="badge">{}</span>', data[self.field])
```

A column that returns markup as a plain string shows its tags as text: harmless, and easy to see. A column
whose cells the page reads as data rather than shows (a lookup's key, a url for a script) opts out with the
class attribute `page_escape = False`, or the keyword `page_escape=False`. A column that builds markup of its
own round text it reads can override `page_value(value)` to escape the text alone on its way to the page, as
`TextFieldColumn` does to keep its line breaks. A single table follows its own `escape_cells` (`True` or
`False`) when it has one, whatever the setting.

A lookup goes the same way. The `[key, label]` pairs a column hands the page for a `ReplaceLookup` render (a
`ManyToManyColumn`'s names, a `BooleanColumn`'s `replace`) have their labels escaped unless marked safe, and
their keys escaped as the cells are, so a lookup keyed by stored text still finds its cells. A `BooleanColumn`'s
`replace` is html by definition and is marked safe for you.

Only the page is escaped. `get_table_array` still gives the Excel download, the clipboard and a spreadsheet
the text as it was typed; the page writers use `get_page_array`. It is off unless the setting turns it on.

### Table Options

Common options passed via `table.table_options`:

```python
table.table_options['pageLength'] = 50
table.table_options['no_col_search'] = True
table.table_options['scrollX'] = True
table.table_options['ajax_url'] = '/custom/ajax/url/'
table.table_options['row_href'] = [render_replace(column='id', html='/detail/%1%/')]
table.table_options['sticky_header'] = True
table.table_options['resizable_columns'] = True
```

### Sticky column headings

`table.table_options['sticky_header'] = True` keeps a table's column headings in view while its rows scroll under
them. The headings stick to the top of whatever scrolls the table: the window, or the nearest box with its `overflow`
set. Off by default.

Where they stop is `--dt-sticky-header-top`, 0 unless something sets it. A page with a bar fixed over the window sets
it to the bar's height once, for every table, and back to 0 inside a box that scrolls on its own:

```css
body { --dt-sticky-header-top: 56px; }
.modal-body { --dt-sticky-header-top: 0px; }
```

A table can give its own instead, and it wins over the page's: a CSS length (`'4rem'`, `'calc(4rem + 2px)'`,
`'var(--bar-height)'`) or a number of pixels (`56`, or `'56'`). So `0` turns the option on at 0px; only `False` or
`None` turns it off. Any other string (`'auto'`, `'inherit'`, a word) is refused with a console warning, and the
headings stop where the page says.

The headings take a background so the rows don't show through them, `--dt-sticky-header-background`. It is white
unless set (a dark theme sets its own), and it shows whether or not the headings are stuck. Their `z-index` is
`--dt-sticky-header-z-index`, 10 unless set: over a raised control in a row, under a fixed navigation bar, a modal
and a row's dropdown menu.

A table that scrolls (`scrollX`, `scrollY`) sticks the box DataTables keeps its headings in. Any other table sticks
its `thead`, and its borders are left as the page draws them. Where those are collapsed (Bootstrap collapses every
table), the rule under the headings is drawn with the table and stays behind once they stick, so while they are held
over the rows the headings draw one of their own: `--dt-sticky-header-rule`, DataTables' heading rule unless set. At
rest the table looks exactly as it does without the option. Either works whatever a `dom` string or a `layout` puts
round the table. A box between the table and the one that scrolls must leave its `overflow` visible: a sticky element
sticks inside its nearest box that clips, so one with `overflow: hidden` holds the headings in place.

### Resizable columns

`table.table_options['resizable_columns'] = True` lets the user drag the edge of a column heading to change the
column's width. Off by default.

A table keeps its overall width, so what one column gains the column after it loses, and the last column has no
handle. A table with `scrollX` gets wider instead, and every column has one. A column goes no narrower than 30px. The
box round a `scrollX` table must not grow with it, or it never scrolls: inside a flex container, give the box
`min-width: 0`.

The widths are saved in the table's state, in the browser, along with its sort and filters, and last as long as those
do. A double click on any handle drops them and goes back to the automatic widths. The reset table link does not: it
puts back the sort, filters and shown columns, and leaves the widths as they were dragged. A `width` given to a column
in Python is where it starts.

Until a column is dragged the table is laid out as it is without the option. After that long words break to fit their
column, and cells that may not wrap (`nowrap`, `dt-nowrap`) are cut short with an ellipsis. The handles sit in the
title row, so a table with `no_titles` shows none, and nor does a heading that spans several columns. Their colours are
`--dt-column-resizer-color` and, while pointed at or dragged, `--dt-column-resizer-active-color`.

### While a table is built

The table is written into the page before the script that builds it runs, and that script waits for the document
to be ready. Until then the table is hidden, keeping its space, and a spinner with "Loading..." shows over it. Both go
once DataTables has built it.

`datatables/table.html` draws the table with the class `datatable-pending` and the message (`.datatable-loading`) as
the element straight before it, and takes the class off once the table has been set up, whether or not that worked.
`datatables.css` hides `table.datatable-pending:not(.dataTable)` and shows the message only while the table after it
is still pending. A template of your own that draws the table instead needs all three: the class, the message
straight before the table, and taking the class off after set-up.

### Column permissions

Name a function in `settings.DJANGO_ADVANCED_PERMISSION_CHECK` and `add_columns` asks it about every
column:

```python
DJANGO_ADVANCED_PERMISSION_CHECK = 'myproject.permissions.check'

def check(request, kind, name, obj=None):  # kind 'column', name the column_name, obj the table
    return not (name == 'margin' and obj.table_id == 'orders')
```

A refused column is left out of the table altogether: it is not drawn, not queried, not exported
and not offered in the column chooser, so its data never reaches the browser. `sort()`,
`remove_columns()` and `add_js_filters()` skip a refused column rather than failing, whether it is named
in full, by field or by the last part of its name; a js filter that sums a refused column is left out
as well. Anything else that looks a refused column up, such as `table.column()`, raises
`RefusedColumnError`, a `DatatableError`. The refused columns are in `table.refused_columns`, keyed by
name. Refusing the id column leaves rows that cannot be refreshed or linked to, and logs a warning.
Name columns rather than give positions in `table_options` (`order`, `column_id`): a refused column
moves every column after it, and only positions worked out from names are moved with them.

`request` is `None` for a table built without a view, such as one a project builds for tree-grid rows
or an export, so a check should allow for that. With the setting unset every column is added. A table
built with `cache_data` keeps a separate copy for each set of refused columns. The library's own
tables (the column chooser, the multi-select widget's tick column, `OrderedDatatable`'s handle columns)
pass `check_permissions=False` to `add_columns`, which a project can do too.
ajax-advanced-helpers and django-advanced-modals read the same setting, each
with a `kind` of its own.

### Reordering rows

`ReorderDatatableView` shows a model's rows in the order of its `order_field` and saves the order a drag
leaves them in. Rows are shown, and a drag is read, in `row_order`: by default the order field and then the
primary key, so rows that share a value always come in the same order. Set `row_order` on the view (for
example `('order', 'name', 'pk')`) to break ties another way.

A drag saves each row whose position changed with `save()`, in one transaction, so `auto_now` fields and
signals see it. A handle let go where it was saves nothing. Positions are whole numbers from 0, saved as sent; a
payload that is not a list of `[position, pk]` pairs, or has a negative position, is ignored. A sort for a table
the view does not have raises `BadRequest`. The pks come from the page, so a drag writes only the rows the table
is drawn from -- the view's `get_table_query`, with the table's filters and `view_filter` -- and skips any other.

`reorder(model, order_field, sort_data, order_by=None, queryset=None)` saves a drag outside the view. Pass
`order_by` as the order the rows were shown in, and a drag that leaves them in that order writes nothing. Without
it the shown order is not known, so the positions sent are always saved. Pass `queryset` as the rows the drag may
write; without it, any row of the model the payload names is.

Override `can_reorder()` to decide who may drag. When it returns `False` the rows are shown in order with no
handle column and no dragging, and a sort sent anyway raises `PermissionDenied`. The table is built with the
view, so column permission checks are given its request.

## Demo Application

A Docker-based demo is included with sample data and 15+ examples covering filters, plugins, editing, rendering, and more.

```bash
docker-compose up
```

Then visit [http://localhost:8006](http://localhost:8006).

## Dependencies

- Python >= 3.6
- Django
- [ajax-advanced-helpers](https://github.com/django-advance-utils/ajax-advanced-helpers) >= 1.0.1

Optional:
- `openpyxl` -- for Excel export
- `redis` -- for table caching

## License

MIT
