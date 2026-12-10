import json

from ajax_helpers.utils import is_ajax, ajax_command
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.http.response import HttpResponseBase
from django.views.generic import TemplateView

from django_datatables.datatables import DatatableTable
from django_datatables.detect_device import detect_device
from django_datatables.models import SavedState


class DatatableView(TemplateView):
    model = None
    # Set True to make add_table default to ServerSideTable so the database
    # handles paging/sorting/searching instead of the browser.
    server_side = False
    table_classes = None
    table_options = None
    ajax_commands = ['row']

    command_response : callable
    add_command: callable


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tables = {}
        self.dispatch_context = None

    def row_edit(self, **kwargs):
        """Save a cell edited in place: a column the table made editable (``edit_fields``), on a row the table shows.

        The table, the column's index and the row's id all come from the page, so each is checked against the table,
        set up as it is drawn, before a row is read. A column the table did not make editable is refused (403), and a
        row outside the rows the page's table is drawn from - the view's ``get_table_query``, with the table's filters,
        exclude and ``view_filter`` - is not found (404), as an unknown table is not. The row comes back as
        ``refresh_row`` reads it, or as ``null`` when the edit took it out of the table.
        """
        table = self.table_named(kwargs.get('table_id'))
        if table is None:
            raise Http404('No such table')
        self.setup_tables(table_id=table.table_id)
        changed = (kwargs.get('changed') or [None])[0]
        column = table.editable_column(changed)
        if column is None:
            raise PermissionDenied('The column is not editable')
        row_id = table.parse_row_id(kwargs.get('row_no'))
        if row_id is None or not self.table_shows_row(table, row_id):
            raise Http404('No such row in the table')
        row_object = table.model.objects.get(pk=row_id)
        row_data = json.loads(kwargs['row_data'])
        column.alter_object(row_object, row_data[int(changed)])
        return table.refresh_row(self.request, kwargs['row_no'])

    def row_refresh(self, **kwargs):
        """Re-render one row: the ``{row: 'refresh'}`` command. The table is set up as it is drawn
        (``setup_tables``, so ``setup_<table_id>`` and ``view_filter`` apply), and a row outside the rows the page's
        table is drawn from, a row id that is not one, or a table this view does not have answers ``null``."""
        table = self.table_named(kwargs.get('table_id') or next(iter(self.tables), None))
        if table is None:
            return self.command_response('null')
        self.setup_tables(table_id=table.table_id)
        row_id = table.parse_row_id(kwargs.get('row_no'))
        if row_id is None or not self.table_shows_row(table, row_id):
            return self.command_response('null')
        return table.refresh_row(self.request, kwargs['row_no'])

    def row_refresh_many(self, **kwargs):
        """Re-render many rows: the ``{row: 'refresh_many'}`` command. As ``row_refresh``, only rows the page's table
        is drawn from (``shown_pks``) are sent; the others, and ids that are not one, are left out."""
        table = self.table_named(kwargs.get('table_id') or next(iter(self.tables), None))
        if table is None:
            return self.command_response('null')
        self.setup_tables(table.table_id)
        row_nos = kwargs.get('row_nos')
        if not isinstance(row_nos, (list, tuple)):
            row_nos = ()
        row_nos = [row_no for row_no in row_nos if isinstance(row_no, str)]
        shown = self.shown_pks(table, (pk for pk in map(table.parse_row_id, row_nos) if pk is not None))
        return table.refresh_rows(self.request, [row_no for row_no in row_nos if table.parse_row_id(row_no) in shown])

    def table_named(self, table_id):
        """The view's table with this id, or None: an id from the page may be anything, a list included."""
        return self.tables.get(table_id) if isinstance(table_id, str) else None

    def table_query(self, table):
        """The rows the page's table is drawn from: its ``table_data`` when it has some, as the page is then drawn
        from them, else the view's ``get_table_query``, as a ``datatable_data`` load reads it, with ``max_records`` off.
        Call it once the table is set up (``setup_tables``)."""
        if table.table_data is not None:
            return table.table_data
        max_records, table.max_records = table.max_records, None
        try:
            return self.get_table_query(table, **(getattr(self, 'kwargs', None) or {}))
        finally:
            table.max_records = max_records

    def shown_pks(self, table, pks):
        """Which of these primary keys the rows the page's table is drawn from (``table_query``) hold. Call it once the
        table is set up (``setup_tables``).

        Only these keys go to the database. Rows a view hands over as a list are searched here, rather than sending
        every row's key back in one statement, which for a long list runs past the database's limit on parameters.
        Keys are compared as the primary key field reads them (the table's ``pk_value``), so a ``CharField`` key
        holding digits matches the number a row id is read as, and are handed back as the caller gave them."""
        pks = set(pks)
        if not pks:
            return set()
        held = table.query_pks(self.table_query(table))
        if not isinstance(held, list):
            held = table.model.objects.filter(pk__in=pks).filter(pk__in=held).values_list('pk', flat=True)
        found = {table.pk_value(pk) for pk in held} - {None}
        return {pk for pk in pks if table.pk_value(pk) in found}

    def table_shows_row(self, table, pk):
        """Whether the rows the page's table is drawn from - the view's ``get_table_query``, as a ``datatable_data``
        load reads it, with ``max_records`` off - include the row with this primary key. Call it once the table is set
        up (``setup_tables``)."""
        return table.query_has_row(self.table_query(table), pk)

    def view_filter(self, query, table):
        if hasattr(table.model, 'query_filter'):
            return table.model.query_filter(query, self.request, table=table)
        return query

    def add_table(self, table_id, table_class=None, **kwargs):
        if table_class is None:
            if self.server_side:
                from django_datatables.datatables.server_side import ServerSideTable
                table_class = ServerSideTable
            else:
                table_class = DatatableTable
        self.tables[table_id] = table_class(table_id, table_options=self.table_options,
                                            table_classes=self.table_classes, view=self, **kwargs)

    def add_tables(self):
        self.add_table(type(self).__name__.lower(), model=self.model)

    def setup_tables(self, table_id=None):
        for t_id, table in self.tables.items() if not table_id else [(table_id, self.tables[table_id])]:
            getattr(self, 'setup_' + t_id, self.setup_table)(table)
            table.view_filter = self.view_filter

    @staticmethod
    def max_records_warning(table):
        table.ajax_commands.append(
            ajax_command('html', selector=f'#{table.table_id}-above',
                         html=f'<div class="alert alert-warning"><b>Not all results shown.</b> '
                              f'Limited to {table.max_records}</div>')
        )

    def dispatch(self, request, *args, **kwargs):
        self.add_tables()
        self.dispatch_context = detect_device(request)
        return super(DatatableView, self).dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @staticmethod
    def setup_table(table):
        pass

    @staticmethod
    def get_table_query(table, **kwargs):
        return table.get_query(**kwargs)

    def post(self, request, *args, **kwargs):
        if request.POST.get('datatable_data'):
            from django_datatables.datatables.server_side import ServerSideTable
            table = self.tables.get(request.POST['table_id'])
            if table is None:
                # A draw for a table this view does not have - the page that requested it has
                # already been replaced, so there are no rows to return.
                return HttpResponse('{"data":[]}', content_type='application/json')
            self.setup_tables(table_id=table.table_id)
            results = self.get_table_query(table, **kwargs)
            if isinstance(table, ServerSideTable):
                table_data = table.get_server_side_json(request, results, request.POST)
                return HttpResponse(table_data, content_type='application/json')
            if table.cache_data is True:
                from django_datatables.cache import DataTableCache
                datatable_cache = DataTableCache()
                cache = datatable_cache.get_cache(table)
                if cache:
                    return HttpResponse(cache, content_type='application/json')
            table_data = table.get_json(request, results)
            if table.cache_data is True:
                datatable_cache.store_cache(table, table_data)
            return HttpResponse(table_data, content_type='application/json')
        if hasattr(super(), 'post'):
            # noinspection PyUnresolvedReferences
            return super().post(request, *args, **kwargs)
        elif is_ajax(request) and request.content_type == 'application/json':
            response = json.loads(request.body)
            raise Exception(f'May need to use AjaxHelpers Mixin or'
                            f' add one of these \n{", ".join(response.keys())}\nto ajax_commands ')

    def sent_column(self, column_values, extra_data):
        pass

    def get_context_data(self, **kwargs):
        self.setup_tables()
        context = super().get_context_data(**kwargs)
        if len(self.tables) == 1:
            context['datatable'] = self.tables[list(self.tables.keys())[0]]
        else:
            context['datatables'] = self.tables
        context.update(self.add_to_context(**kwargs))
        return context

    def add_to_context(self, **kwargs):
        return {}

    def button_datatable_save_state(self, state, table_id, **kwargs):
        saved_state = SavedState.objects.get_or_create(name=kwargs['name'], table_id=table_id)[0]
        saved_state.state = json.dumps(state)
        saved_state.save()
        return self.command_response('delay', time=1)

    def button_datatable_load_state(self, table_id, name, state_id, **kwargs):
        saved_state = SavedState.objects.get(id=int(state_id))
        self.add_command('restore_datatable', state=saved_state.state, table_id=table_id, state_id=saved_state.id)
        return self.command_response('reload')

    def row_column(self, **kwargs):
        """Hand a post from an input in a row's cell (``django_datatables.b_r``) to its column's own ``row_column``.

        The table, the column's index and the row all come from the page, so the table is set up as it is drawn and
        each is checked before the column is called. Not found (404): an unknown table, a column the table does not
        have or one with no ``row_column`` of its own, and a row outside the rows the page's table is drawn from (its
        ``table_data``, or the view's ``get_table_query`` with the table's filters, exclude and ``view_filter``:
        ``table_shows_row``). The row is named by ``row_no``, read by its key (``row_key``), so a table with no id
        column, whose rows have no id, has none to post. When ``row_data`` is posted, its id cell must name the same
        row. Its other cells come from the page as they are, so a column reads anything else it acts on from the row.
        """
        table = self.table_named(kwargs.get('table_id'))
        if table is None:
            raise Http404('No such table')
        self.setup_tables(table_id=table.table_id)
        column = table.column_at(kwargs.get('column'))
        if column is None or not hasattr(column, 'row_column'):
            raise Http404('No such column')
        row_id = table.row_key(kwargs.get('row_no'))
        if (row_id is None or table.setup_column_id() is None or not self.posted_row_is(table, row_id, kwargs)
                or not self.table_shows_row(table, row_id)):
            raise Http404('No such row in the table')
        response = column.row_column(**kwargs)
        if isinstance(response, HttpResponseBase):
            return response
        return self.command_response(response)

    @staticmethod
    def posted_row_is(table, row_id, kwargs):
        """Whether the row a post sends (``row_data``, its cells as a json list) has ``row_id`` in its id cell, or no
        row was sent. Call it once the table's id column is found (``setup_column_id``)."""
        if 'row_data' not in kwargs:
            return True
        try:
            row = json.loads(kwargs['row_data'])
        except (TypeError, ValueError):
            return False
        column_id = table.table_options['column_id']
        return (isinstance(row, list) and column_id < len(row)
                and table.pk_value(table.page_key(row[column_id])) == row_id)
