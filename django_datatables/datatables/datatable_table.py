import html
import json
import logging
from functools import cached_property
from inspect import isclass
from typing import TypeVar, Dict

from ajax_helpers.utils import random_string
from django.core.exceptions import ValidationError
from django.db import models
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe
from django_menus.menu import MenuItem, HtmlMenu

from django_datatables.constants import HIDE_OPTIONAL, HIDE_VISIBILITY
from django_datatables.helpers import convert_to_q
from django_datatables.datatables.column_initialiser import ColumnInitialisor
from django_datatables.datatables.datatable_error import DatatableError, RefusedColumnError
from django_datatables.escaping import escape_cells_setting, page_cell
from django_datatables.filters import DatatableFilter
from django_datatables.models import SavedState
from django_datatables.permissions import is_permitted

logger = logging.getLogger(__name__)

KT = TypeVar('KT')
VT = TypeVar('VT')


class DatatableExcludedRow(Exception):
    pass


class DatatableTable:
    datatable_template = 'datatables/table.html'
    column_initialisor_cls = ColumnInitialisor

    edit_options = {}
    edit_fields = []
    query_manager = 'objects'
    # Whether this table escapes its cells for the page (see django_datatables.escaping). None follows the
    # DATATABLES_ESCAPE_CELLS setting; True or False decides for this table alone.
    escape_cells = None

    def __init__(self, table_id=None, model=None, table_options=None, table_classes=None, view=None, **kwargs):
        self.columns = []
        self.refused_columns = {}
        self.table_id = table_id if table_id else random_string()
        self.table_options: Dict[KT, VT] = {'pageLength': 100}
        self.view = view
        if table_options:
            self.table_options.update(table_options)

        self.ajax_data = True
        self.table_data = None
        self.model = model
        self.page_results = {}
        self.results_limited = False
        self.date_formats = set()

        # django query attributes
        self.initial_filter = {}
        self.initial_values = []
        self.filter = {}
        self.exclude = {}
        self.distinct = None
        self.max_records = None

        # javascript datatable attributes
        self.order_by = []
        self.js_filter_list = []
        self.plugins = []
        self.omit_columns = []

        self.kwargs = kwargs
        self.spreadsheet_config = {}

        self.cache_data = False
        self.cached_linked_tables = []
        self.cache_expiry = None
        self.cache_prefix = ''
        self.ajax_commands = []
        self.show_column_modal = True
        self.hide_options = HIDE_VISIBILITY

        if table_classes:
            self.table_classes = table_classes
        else:
            self.table_classes = ['display', 'compact', 'smalltext', 'table-sm', 'table', 'w-100']

    @property
    def cache_key(self):
        key = f'{self.cache_prefix}:{self.table_id}' if self.cache_prefix else self.table_id
        if self.refused_columns:
            key += ':refused:' + ','.join(sorted(self.refused_columns))
        return key

    def moment_formats_js(self):
        if not self.date_formats:
            return ''
        lines = [f'$.fn.dataTable.moment("{fmt}");' for fmt in sorted(self.date_formats)]
        return mark_safe('\n            '.join(lines))

    def table_class(self):
        return ' '.join(self.table_classes)

    def column(self, column_name):
        return self.find_column(column_name)[0]

    def add_js_filters(self, name_or_template, *column_ids, filter_class=DatatableFilter, **kwargs):
        if isclass(name_or_template):
            filter_class = name_or_template
        if column_ids:
            if isinstance(column_ids[0], (list, tuple)):
                column_ids = column_ids[0]
            for c in column_ids:
                try:
                    self.js_filter_list.append(filter_class(name_or_template, self, column=self.find_column(c)[0],
                                                            **kwargs))
                except RefusedColumnError:
                    pass
                except DatatableError as e:
                    logger.warning('Skipping js filter %r on column %r: %s', name_or_template, c, e)
        else:
            try:
                self.js_filter_list.append(filter_class(name_or_template, self, **kwargs))
            except RefusedColumnError:
                pass

    def js_filter(self, name_or_template, column_id, **kwargs):
        return DatatableFilter(name_or_template, self, column=self.find_column(column_id)[0], **kwargs)

    def add_plugin(self, plugin, *args, **kwargs):
        self.plugins.append(plugin(self, *args, **kwargs))

    @staticmethod
    def extra_filters(query):
        return query

    @staticmethod
    def view_filter(query, table):
        return query

    def base_queryset(self):
        """Starting queryset for get_query().

        Override in a subclass to start from a queryset that already carries per-request
        annotations, so columns can use them as plain fields (sortable, searchable and usable
        by the server-side filters). Everything get_query() adds - column annotations,
        filter/exclude, values(), ordering, view_filter - is applied on top of it.
        """
        return getattr(self.model, self.query_manager)

    def get_query(self, **_kwargs):
        annotations = {}
        annotations_value = {}
        aggregations = {}
        for c in self.columns:
            if c.get_annotations(**self.kwargs):
                annotations.update(c.get_annotations(**self.kwargs))
            if c.annotations_value:
                annotations_value.update(c.annotations_value)
            if c.aggregations:
                aggregations.update(c.aggregations)
        query = self.base_queryset()
        # Use initial values to group_by for annotations
        if self.initial_values:
            query = query.values(*self.initial_values)
        if self.initial_filter:
            query = (query.filter(self.initial_filter) if isinstance(self.initial_filter, models.Q)
                     else query.filter(**self.initial_filter))
        if annotations_value:
            query = query.annotate(**annotations_value).values(*[f for f in annotations_value])
        query = query.annotate(**annotations).exclude(**self.exclude).values(*self.fields())
        if self.order_by or self.distinct is not None or query.query.distinct:
            query = query.order_by(*self.order_by)
        if isinstance(self.filter, models.Q):
            query = query.filter(self.filter)
        else:
            query = query.filter(**self.filter)
        if self.distinct is not None:
            query = query.distinct(*self.distinct)
        if self.max_records:
            query = query[:self.max_records + 1]
        query = self.extra_filters(query=query)
        query = self.view_filter(query, self)
        if aggregations:
            aggregations_data = {}
            for column_name, column_config in aggregations.items():
                aggregations_data.update(query.aggregate(**{column_name: column_config}))
            query = [aggregations_data]

        return query

    def sort(self, *columns):
        self.table_options['order'] = []
        for c in columns:
            sort_order = 'asc'
            if c[0] == '-':
                sort_order = 'desc'
                c = c[1:]
            try:
                self.table_options.setdefault('order', []).append([self.find_column(c)[1], sort_order])
            except RefusedColumnError:
                pass

    def add_column_options(self, column_names, options):
        if isinstance(column_names, str):
            column_names = [column_names]
        for c in self.columns:
            if c.column_name in column_names:
                c.setup_kwargs(options)

    @staticmethod
    def match_column(columns, column_name, by_field=False):
        if not by_field:
            for n, c in enumerate(columns):
                if c.column_name == column_name:
                    return c, n
        for n, c in enumerate(columns):
            if c.field == column_name:
                return c, n
        for n, c in enumerate(columns):
            if c.column_name.split('/')[-1] == column_name:
                return c, n

    def column_refused(self, column_name, by_field=False):
        return (self.match_column(self.columns, column_name, by_field) is None
                and self.match_column(self.refused_columns.values(), column_name, by_field) is not None)

    def find_column(self, column_name, by_field=False):
        found = self.match_column(self.columns, column_name, by_field)
        if found:
            return found
        if self.match_column(self.refused_columns.values(), column_name, by_field):
            raise RefusedColumnError(f'Column {column_name} was refused by the permission check')
        raise DatatableError('Unable to find column ' + column_name)

    def session_key(self):
        return f'{self.view.__class__.__name__}.{self.table_id}'

    def session_id(self):
        request = getattr(self.view, 'request', None)
        if request and hasattr(request, 'session'):
            return getattr(request.session, 'session_key', '-')

    @cached_property
    def session_or_default(self):
        state = self.get_saved_state('_session')
        if state and state.state:
            browser_state = json.loads(state.state)
            if self.session_id() and browser_state['session_id'] == self.session_id():
                return state
        return self.get_saved_state('_default')

    def session_or_default_state(self):
        try:
            return json.loads(self.session_or_default.state) if self.session_or_default else None
        except json.JSONDecodeError:
            pass

    def session_column_visibility(self):
        return self.session_or_default.column_visibility if self.session_or_default else {}

    def session_column_order(self):
        return self.session_or_default.column_order if self.session_or_default else None

    def get_saved_state(self, name):
        # A saved column order or visibility belongs to a user, so a table with no request behind it -- one a
        # tree grid builds for its rows, an export, a test -- has none, rather than failing to be built. Every
        # add_columns() asks for it.
        user = getattr(getattr(self.view, 'request', None), 'user', None)
        if user is None:
            return None
        return SavedState.objects.filter(name=name, user_id=user.id,
                                         table_id=self.table_id, view_class=self.view.__class__.__name__).first()

    def column_permitted(self, column):
        if is_permitted(getattr(self.view, 'request', None), 'column', column.column_name, self):
            return True
        self.refused_columns[column.column_name] = column
        return False

    def show_column(self, column):
        if not column.enabled:
            return False
        if column.options.get('hidden'):
            return True
        if self.view and getattr(self.view, 'all_columns', False):
            return True
        hide_options = column.hide_options or self.hide_options
        if not self.session_column_visibility():
            return not hide_options == HIDE_OPTIONAL
        if not self.session_column_visibility().get(column.column_name, True):
            if hide_options == HIDE_VISIBILITY:
                column.options['hidden'] = True
            else:
                return False
        return True

    def add_columns(self, *columns, check_permissions=True):
        order = self.session_column_order()
        hidden_order = -1000
        for c in columns:
            new_columns = self.column_initialisor_cls(self.model, c, table=self).get_columns()
            if order:
                for nc in new_columns:
                    nc.order = order.get(nc.column_name, hidden_order)
                    hidden_order += 1
            self.columns += [nc for nc in new_columns
                             if (nc.enabled and (not check_permissions or self.column_permitted(nc))
                                 and self.show_column(nc))]
        if order:
            def sort_order(column):
                return getattr(column, 'order', 9999)
            self.columns.sort(key=sort_order)
        return self

    def fields(self):

        def add_fields(current_fields, new_fields):
            if isinstance(new_fields, (tuple, list)):
                current_fields.update(new_fields)
            else:
                current_fields.add(new_fields)

        fields = set()
        for p in self.get_result_processes():
            if hasattr(p, 'field'):
                add_fields(fields, p.field)
        for c in self.columns:
            if c.field and 'calculated' not in c.options:
                add_fields(fields, c.field)
        return fields

    def all_names(self):
        return [c.column_name for c in self.columns]

    def all_titles(self):
        return [mark_safe(str(c.title) + ('' if not c.popover else c.popover_html.format(c.popover)))
                for c in self.columns]

    def hidden_side_bar(self):
        if self.session_or_default:
            return self.session_or_default_state().get('hidden_side_bar')
        return self.table_options.get('hidden_side_bar', False)

    def render(self):
        rendered_strings = []
        for p in self.plugins:
            rendered_strings.append(p.render())
        rendered_strings.append(render_to_string(self.datatable_template, {'datatable': self}))
        return mark_safe(''.join(rendered_strings))

    def setup_column_id(self):
        if 'column_id' not in self.table_options:
            try:
                self.table_options['column_id'] = self.find_column('id', True)[1]
                return self.columns[self.table_options['column_id']]
            except RefusedColumnError:
                logger.warning('The permission check refused the id column of table %r, so its rows cannot be '
                               'refreshed or linked to', self.table_id)
            except DatatableError:
                pass
        else:
            return self.columns[self.table_options['column_id']]

    @property
    def local_storage_key(self):
        view = self.view.__class__.__name__ if self.view else 'NoView'
        return f'Datatable_{view}_{self.table_id}'

    def col_def_str(self):
        self.setup_column_id()
        options = dict(self.table_options)
        request = getattr(self.view, 'request', None)
        if self.table_data is not None:
            options['data'] = self.get_page_array(request, self.table_data)
        elif not self.ajax_data:
            options['data'] = self.get_page_array(request, self.get_query())
        elif request is not None:
            # Pin the draw url to the request that rendered the table. Without it the js falls back
            # to window.location, so a draw that fires after the browser has navigated posts this
            # table_id to whatever view it has moved on to.
            options.setdefault('ajax_url', request.get_full_path())

        options['columnDefs'] = [dict({'targets': i, 'name': c.column_name}, **c.style())
                                 for i, c in enumerate(self.columns)]
        table_vars = {
            'field_ids': self.all_names(),
            'colOptions': [self.page_options(c) for c in self.columns],
            'tableOptions': options,
            'local_storage_key': self.local_storage_key,
            # The page's own scripts read a cell back as text -- the in-place editor fills its input from one --
            # so they need to know whether the cells reach them escaped.
            'escape_cells': self.escapes_cells(),
        }
        if self.session_or_default:
            table_vars['state'] = self.session_or_default_state()
        if request and hasattr(request, 'session'):
            table_vars['session_id'] = getattr(request.session, 'session_key', '-')
        col_def_str = json.dumps(table_vars, separators=(',', ':'))
        return col_def_str

    def table_json_data(self):
        request = getattr(self.view, 'request', None)
        return json.dumps(self.get_table_array(request, self.get_query()))

    def spreadsheet_params(self):
        params = [f'columns: [{",".join([c.spreadsheet_init() for c in self.columns])}]',
                  f'data: {self.table_json_data()}',
        ]
        if self.table_options.get('on_change') == 'row':
            params.append('onchange: spreadsheets.spreadsheet_change')
        elif self.table_options.get('on_change') == 'whole':
            params.append('onchange: spreadsheets.spreadsheet_change_whole')

        for k, v in self.spreadsheet_config.items():
            if isinstance(v, bool):
                params.append(f'{k}: {str(v).lower()}')
            elif isinstance(v, (dict, list)):
                params.append(f'{k}: {json.dumps(v)}')
            elif isinstance(v, int):
                params.append(f'{k}: {v}')
            else:
                params.append(f'{k}: "{v}"')
        return mark_safe(f"{{{','.join(params)}}}")

    def spreadsheet_options(self):
        commands = [f'sheet.hideColumn({c_no})' for c_no, c in enumerate(self.columns) if c.options.get('hidden')]
        if self.table_options.get('hide_index'):
            commands.append('sheet.hideIndex()')
        return ';'.join(commands)

    def get_result_processes(self):
        result_processes = {}
        for c in self.columns:
            result_processes.update(c.result_processes)
        return result_processes.values()

    def get_table_array(self, request, results):
        result_processes = self.get_result_processes()
        for p in result_processes:
            p.setup_results(request, self.page_results)
        for c in self.columns:
            c.setup_results(request, self.page_results)
        results_list = []
        if self.max_records and len(results) > self.max_records:
            results = results[:self.max_records]
            self.results_limited = True
            if hasattr(self.view, 'max_records_warning'):
                self.view.max_records_warning(self)
        for data_dict in results:
            try:
                for p in result_processes:
                    p.row_result(data_dict, self.page_results)
                results_list.append([c.row_result(data_dict, self.page_results) for c in self.columns])
            except DatatableExcludedRow:
                pass
        return results_list

    def escapes_cells(self):
        """Whether this table escapes its cells for the page: its own ``escape_cells``, or the setting."""
        return escape_cells_setting() if self.escape_cells is None else bool(self.escape_cells)

    def page_rows(self, rows):
        """``rows`` as the page gets them. While the table escapes its cells, each cell's text is escaped unless
        it is marked safe or its column opts out (``page_escape = False``); otherwise they are as they were."""
        if not self.escapes_cells():
            return rows
        return [[cell if column.page_escape is False else column.page_value(cell)
                 for cell, column in zip(row, self.columns)] for row in rows]

    def page_options(self, column):
        """A column's options as the page gets them. A lookup is ``[key, label]`` pairs the page's ``ReplaceLookup``
        writes a label of into markup, found by matching its key against the cell. So while the table escapes its
        cells, each label is escaped unless it is marked safe, and each key the way the column's cells are, so a
        lookup keyed by stored text still matches them. A column that opts out (``page_escape = False``) keeps
        both as they are, as it keeps its cells. ``column.options`` itself is left as it is."""
        options = column.options
        lookup = options.get('lookup')
        if not lookup or column.page_escape is False or not self.escapes_cells():
            return options
        return {**options, 'lookup': [[column.page_value(entry[0]), page_cell(entry[1]), *entry[2:]]
                                      for entry in lookup]}

    def get_page_array(self, request, results):
        """``get_table_array`` for the page: what every writer of rows for the page sends. Anything that is
        not a page -- a download, the clipboard, a spreadsheet -- reads ``get_table_array``."""
        return self.page_rows(self.get_table_array(request, results))

    def get_json(self, request, results):
        return_data = {'data': self.get_page_array(request, results)}
        if self.ajax_commands:
            return_data['ajax_commands'] = self.ajax_commands
        return json.dumps(return_data, separators=(',', ':'), default=str)

    def refresh_row_command(self, request, row_id):
        """The ``refresh_row`` command for one row, read as the page reads the table's rows.

        The table's ``filter`` is narrowed to the row on a copy and put back afterwards, as ``refresh_rows_command``
        does, so a ``Q`` filter works and a filter dict a view shares between tables keeps no row id. A row id that is
        not one, or a row the table no longer gives (an edit can take it out), answers ``null``. A table with no id
        column answers None, as before.
        """
        id_column = self.setup_column_id()
        if id_column is None:
            return None
        pk = self.parse_row_id(row_id)
        if pk is None:
            return {'function': 'null'}
        table_filter, max_records = self.filter, self.max_records
        self.max_records = None
        try:
            self.filter = convert_to_q(table_filter) & models.Q(**{id_column.field: pk})
            rows = self.get_page_array(request, self.get_query())
        finally:
            self.filter, self.max_records = table_filter, max_records
        if not rows:
            return {'function': 'null'}
        return {'function': 'refresh_row', 'row_no': row_id, 'data': rows[0], 'table_id': self.table_id}

    def refresh_row(self, request, row_id):
        return JsonResponse([self.refresh_row_command(request, row_id)], safe=False)

    def column_at(self, index):
        """The column at this index, or None: an index from the page may be anything."""
        try:
            index = int(index)
        except (TypeError, ValueError):
            return None
        return self.columns[index] if 0 <= index < len(self.columns) else None

    def editable_column(self, index):
        """The column at this index when the table made it editable in place (``edit_fields``), else None.

        Every column has ``alter_object``, so a row edit must ask first: only the columns in ``edit_fields`` are drawn
        with an input, and the index arrives from the page."""
        column = self.column_at(index)
        return column if column is not None and column.column_name in self.edit_fields else None

    def shows_row(self, pk):
        """Whether the table's own query - its filters, exclude, ``extra_filters`` and ``view_filter`` - gives the row
        with this primary key, so that a row edit acts only on a row the table could have drawn. A view that narrows
        the rows further in ``get_table_query`` asks ``DatatableView.table_shows_row`` instead."""
        max_records, self.max_records = self.max_records, None
        try:
            return self.query_has_row(self.get_query(), pk)
        finally:
            self.max_records = max_records

    def query_pks(self, query):
        """The primary keys of the rows ``query`` - the table's rows as its query or a view's ``get_table_query``
        gives them - holds: a subquery for an unsliced queryset, otherwise a list read from its rows by the id column
        (or their ``pk``, for a table with none), so rows collapsed into aggregates give none."""
        if isinstance(query, models.QuerySet) and not query.query.is_sliced and not query.query.combinator:
            return query.values('pk')
        id_column = self.setup_column_id()
        key = id_column.field if id_column is not None else 'pk'
        return [row[key] for row in query if isinstance(row, dict) and row.get(key) is not None]

    def query_has_row(self, query, pk):
        """Whether ``query`` - the table's rows as its query or a view's ``get_table_query`` gives them - holds the
        row with this primary key.

        An unsliced queryset is narrowed to the row. Anything else - a list a view made of the rows, a sliced or
        combined queryset - is searched by the table's id column, so rows collapsed into aggregates, which have no
        id, hold no row, and neither does a table with no id column."""
        if isinstance(query, models.QuerySet) and not query.query.is_sliced and not query.query.combinator:
            return query.filter(pk=pk).exists()
        id_column = self.setup_column_id()
        pk = self.pk_value(pk)
        if id_column is None or pk is None:
            return False
        return any(isinstance(row, dict) and self.pk_value(row.get(id_column.field)) == pk for row in query)

    def pk_value(self, pk):
        """``pk`` as the model's primary key field reads it, or None where it cannot be read. A row id from the page
        is read as a number, and the database hands back a ``CharField`` key as text, so keys are compared this way.
        A table with no model compares its keys as text, the way a row id carries them."""
        if self.model is None:
            return None if pk is None else str(pk)
        try:
            return self.model._meta.pk.to_python(pk)
        except (TypeError, ValueError, OverflowError, ValidationError):
            return None

    MAX_ROW_ID = 2 ** 63 - 1
    REFRESH_BATCH_SIZE = 500

    @classmethod
    def parse_row_id(cls, row_id):
        if not isinstance(row_id, str) or not row_id.startswith('i'):
            return None
        digits = row_id[1:]
        if not digits or len(digits) > 19 or not (digits.isascii() and digits.isdecimal()):
            return None
        value = int(digits)
        return value if value <= cls.MAX_ROW_ID else None

    def row_key(self, row_no):
        """The key a row id from the page names, or None when it names none. A row's id is ``'i'`` and its id
        column's value; the value is read as the key field reads it (``pk_value``), so a text or UUID key is read as
        well as a number. A number past what a key can hold names none."""
        if not isinstance(row_no, str) or len(row_no) < 2 or not row_no.startswith('i'):
            return None
        key = self.pk_value(self.page_key(row_no[1:]))
        if isinstance(key, int) and not -self.MAX_ROW_ID <= key <= self.MAX_ROW_ID:
            return None
        return key

    def page_key(self, value):
        """A key as the page sends it back - after a row id's ``'i'``, or in a row's id cell - as the id column holds
        it. While the table escapes the id column's cells for the page (``page_rows``), a text key reaches the page
        escaped and the page builds the row's id from it, so it is unescaped; otherwise it is as it came."""
        id_column = self.setup_column_id()
        if (isinstance(value, str) and id_column is not None and id_column.page_escape is not False
                and self.escapes_cells()):
            return html.unescape(value)
        return value

    def refresh_rows_command(self, request, row_ids):
        ids = list(dict.fromkeys(i for i in map(self.parse_row_id, row_ids or ()) if i is not None))
        rows = {}
        id_column = self.setup_column_id()
        if id_column is not None and ids:
            table_filter, max_records = self.filter, self.max_records
            self.max_records = None
            try:
                column_id = self.table_options['column_id']
                for start in range(0, len(ids), self.REFRESH_BATCH_SIZE):
                    batch = ids[start:start + self.REFRESH_BATCH_SIZE]
                    self.filter = convert_to_q(table_filter) & models.Q(**{f'{id_column.field}__in': batch})
                    table_rows = self.get_table_array(request, self.get_query())
                    # Keyed by the id as read; the page gets the row as it gets any other.
                    for row, page_row in zip(table_rows, self.page_rows(table_rows)):
                        rows[f'i{row[column_id]}'] = page_row
            finally:
                self.filter, self.max_records = table_filter, max_records
        return {'function': 'refresh_rows', 'table_id': self.table_id, 'rows': rows}

    def refresh_rows(self, request, row_ids):
        return JsonResponse([self.refresh_rows_command(request, row_ids)], safe=False)

    def delete_row(self, _request, row_id):
        commands = [{'command': 'delete_row', 'row': row_id, 'table': self.table_id}]
        return HttpResponse(json.dumps(commands), content_type='application/json')

    def remove_columns(self, *column_names):
        for n in column_names:
            try:
                del self.columns[self.find_column(n)[1]]
            except RefusedColumnError:
                pass

    def clear_table_menu_item(self):
        return MenuItem(f"django_datatables.DataTables['{self.table_id}'].reset_table()", '',
                        css_classes=f'{self.table_id}-reset-button mr-1',
                        tooltip='Reset Table',
                        link_type=MenuItem.JAVASCRIPT,
                        font_awesome='fas fa-minus-circle')

    def column_menu_item(self):
        return MenuItem(f"ajax_helpers.post_json({{data:"
                        f"{{ajax_method: 'datatable_columns', datatable: '{self.table_id}'}}}})", ' ',
                        css_classes=' ',
                        tooltip='Hide/Order Columns',
                        visible=self.show_column_modal,
                        link_type=MenuItem.JAVASCRIPT,
                        font_awesome='fas fa-columns')

    def collapse_filter_menu_item(self):
        return MenuItem(f"show_hide_filter_block('{self.table_id}', false, true)", '',
                        font_awesome='fas fa-angle-double-left',
                        css_classes=' ',
                        tooltip='Collapse Filter',
                        link_type=MenuItem.JAVASCRIPT,
                        attributes={'id': f'collapse-{self.table_id}'})

    def expand_filter_menu_item(self):
        return MenuItem(f"show_hide_filter_block('{self.table_id}', true, true)", '',
                        font_awesome='fas fa-angle-double-right',
                        link_type=MenuItem.JAVASCRIPT,
                        css_classes=' ',
                        attributes={'id': f'collapse-{self.table_id}'})

    def collapse_all(self):
        return MenuItem(f"collapse_all('{ self.table_id }')", '',
                        link_type=MenuItem.JAVASCRIPT,
                        css_classes=' ',
                        font_awesome='fas fa-caret-square-up')

    def expand_all(self):
        return MenuItem(f"show_all('{ self.table_id }')", '',
                        link_type=MenuItem.JAVASCRIPT,
                        css_classes=' ',
                        font_awesome='fas fa-caret-square-down')

    def filter_menu(self):
        return HtmlMenu(None, template='datatables/icon_menu.html').add_items(self.clear_table_menu_item(),
                                                                              self.column_menu_item(),
                                                                              self.collapse_all(),
                                                                              self.expand_all(),
                                                                              self.collapse_filter_menu_item()).render()

    def collapsed_filter_menu(self):
        return HtmlMenu(None, template='datatables/icon_menu.html').add_items(self.expand_filter_menu_item(),
                                                                              self.column_menu_item(),
                                                                              self.clear_table_menu_item(),).render()


class HorizontalTable(DatatableTable):

    datatable_template = 'datatables/horizontal_table.html'

    def __init__(self, *args, **kwargs):
        pk = kwargs.pop('pk', None)
        kwargs.setdefault('table_classes', ['table', 'table-sm', 'bg-light', 'w-100'])
        super().__init__(*args, **kwargs)
        if pk:
            self.filter['pk'] = pk

    def model_table_setup(self):
        return mark_safe(json.dumps({'initsetup': json.loads(self.col_def_str()),
                                     'data': self.get_page_array(self.kwargs.get('request'), self.get_query()),
                                     'row_titles': self.all_titles(),
                                     'table_id': self.table_id,
                                     }))
