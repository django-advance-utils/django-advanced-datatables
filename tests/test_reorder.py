from types import SimpleNamespace

import django
import pytest
from django.conf import settings

if not settings.configured:
    settings.configure(
        INSTALLED_APPS=['django.contrib.contenttypes', 'django.contrib.auth', 'django_datatables'],
        DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
        USE_TZ=True,
    )
    django.setup()

from django.core.exceptions import BadRequest, PermissionDenied  # noqa: E402
from django.db import connection, models  # noqa: E402
from django.db.models.signals import post_save  # noqa: E402

from django_datatables.reorder_datatable import OrderedDatatable, ReorderDatatableView, reorder  # noqa: E402


class Stage(models.Model):
    name = models.CharField(max_length=20)
    order = models.IntegerField(default=0)

    class Meta:
        app_label = 'django_datatables'


@pytest.fixture(autouse=True)
def stages():
    with connection.schema_editor() as editor:
        editor.create_model(Stage)
    yield
    with connection.schema_editor() as editor:
        editor.delete_model(Stage)


def make(*names, order=0):
    return [Stage.objects.create(name=name, order=order) for name in names]


def shown(order_by=('order', 'pk')):
    return list(Stage.objects.order_by(*order_by).values_list('name', flat=True))


def sort_data(*rows):
    """What the table sends after a drag: each row's new position, with its pk."""
    return [[position, row.pk] for position, row in enumerate(rows)]


def test_a_drag_saves_the_new_positions():
    a, b, c = make('a', 'b', 'c')

    reorder(Stage, 'order', sort_data(c, a, b))

    assert shown() == ['c', 'a', 'b']


def test_rows_sharing_a_value_are_read_in_the_order_they_were_shown():
    a, b, c = make('a', 'b', 'c')

    # The table showed a, b, c (order 0 each, then pk). Moving b to the top must leave c after a.
    reorder(Stage, 'order', sort_data(b, a, c))

    assert shown() == ['b', 'a', 'c']


def test_a_handle_let_go_in_place_writes_nothing():
    rows = make('a', 'b', 'c')

    assert reorder(Stage, 'order', sort_data(*rows), order_by=('order', 'pk')) == 0
    assert list(Stage.objects.values_list('order', flat=True)) == [0, 0, 0]


def test_without_the_shown_order_a_drag_between_tied_rows_is_saved():
    # Shown by name, b (made first) after a. Dragging b above a sends b, a: the order of their primary keys,
    # which is no reason to think nothing moved.
    b, a = make('b', 'a')

    assert reorder(Stage, 'order', sort_data(b, a)) == 1
    assert shown(('order', 'name')) == ['b', 'a']


def test_each_row_is_saved_so_signals_hear_of_it():
    a, b = make('a', 'b')
    saved = []

    def note(sender, instance, **kwargs):
        saved.append(instance.name)

    post_save.connect(note, sender=Stage)
    try:
        reorder(Stage, 'order', sort_data(b, a))
    finally:
        post_save.disconnect(note, sender=Stage)

    # Both held 0: b already holds its new position, so only a is written.
    assert saved == ['a']


def test_a_malformed_payload_writes_nothing():
    a, b = make('a', 'b')

    assert reorder(Stage, 'order', [['x', a.pk], [0, b.pk]]) == 0
    assert reorder(Stage, 'order', [[0]]) == 0
    assert reorder(Stage, 'order', None) == 0
    assert reorder(Stage, 'order', [[float('inf'), a.pk], [0, b.pk]]) == 0
    assert shown() == ['a', 'b']


def test_a_negative_position_writes_nothing():
    a, b = make('a', 'b')

    assert reorder(Stage, 'order', [[-1, a.pk], [0, b.pk]]) == 0
    assert list(Stage.objects.values_list('order', flat=True)) == [0, 0]


def test_positions_with_a_gap_are_saved_as_sent():
    # A row taken out of the table without the positions being renumbered leaves a gap.
    a, b, c = make('a', 'b', 'c')

    reorder(Stage, 'order', [[0, b.pk], [2, a.pk], [3, c.pk]])

    assert list(Stage.objects.order_by('order').values_list('name', 'order')) == [('b', 0), ('a', 2), ('c', 3)]


def test_the_order_the_rows_were_shown_in_decides_whether_anything_moved():
    b, a = make('b', 'a')
    by_name = ('order', 'name')

    assert reorder(Stage, 'order', sort_data(a, b), order_by=by_name) == 0
    assert reorder(Stage, 'order', sort_data(b, a), order_by=by_name) == 1
    assert shown(by_name) == ['b', 'a']


def test_a_failed_save_writes_none_of_the_drag(monkeypatch):
    a, b, c = make('a', 'b', 'c')
    real_save = Stage.save

    def save(self, *args, **kwargs):
        if self.name == 'c':
            raise RuntimeError('refused')
        real_save(self, *args, **kwargs)

    monkeypatch.setattr(Stage, 'save', save)
    with pytest.raises(RuntimeError):
        reorder(Stage, 'order', sort_data(b, c, a))
    assert list(Stage.objects.order_by('pk').values_list('order', flat=True)) == [0, 0, 0]


def test_a_row_that_no_longer_exists_is_skipped():
    a, b = make('a', 'b')

    assert reorder(Stage, 'order', [[0, b.pk], [1, a.pk], [2, 999]]) == 1
    assert shown() == ['b', 'a']


def test_the_shown_order_can_break_ties_by_another_field():
    make('c', 'a', 'b')

    table = OrderedDatatable('stages', model=Stage, order_field='order', row_order=('order', 'name'))

    assert table.row_order == ('order', 'name')
    assert shown(table.row_order) == ['a', 'b', 'c']


def test_table_options_passed_in_are_added_to_the_ordered_ones():
    table = OrderedDatatable('stages', model=Stage, order_field='order', table_options={'scrollX': True})

    assert table.table_options['scrollX'] is True
    assert table.table_options['rowReorder'] is True
    assert table.table_options['dom'] == 't'


def test_a_table_that_cannot_be_reordered_has_no_handle_and_no_drag():
    table = OrderedDatatable('stages', model=Stage, order_field='order', reorderable=False)

    assert table.table_options['rowReorder'] is False
    assert [c.column_name for c in table.columns] == ['index', 'pk']


class StageOrder(ReorderDatatableView):
    model = Stage
    order_field = 'order'
    allowed = True

    def can_reorder(self):
        return self.allowed

    def command_response(self, command, **kwargs):
        return command


def view(allowed=True):
    v = StageOrder()
    v.request = SimpleNamespace(user=None)
    v.allowed = allowed
    v.tables = {}
    v.add_tables()
    return v


def test_the_view_gives_its_table_the_view():
    v = view()

    assert v.tables['stageorder'].view is v


def test_a_view_that_refuses_reordering_gives_no_handles_and_refuses_a_sort():
    a, b = make('a', 'b')
    v = view(allowed=False)

    assert v.tables['stageorder'].reorderable is False
    with pytest.raises(PermissionDenied):
        v.datatable_sort(table_id='stageorder', sort=sort_data(b, a))
    assert shown() == ['a', 'b']


def test_a_saved_column_order_does_not_move_the_position_and_pk_columns(monkeypatch):
    from django_datatables.datatables import DatatableTable

    saved = SimpleNamespace(column_order=['name', 'pk', 'index'], column_visibility={'index': False})
    monkeypatch.setattr(DatatableTable, 'get_saved_state', lambda self, name: saved)
    table = OrderedDatatable('stages', model=Stage, order_field='order', view=SimpleNamespace(request=None))
    table.add_columns('name')

    assert [c.column_name for c in table.columns][:2] == ['index', 'pk']


def test_the_view_saves_a_drag():
    a, b = make('a', 'b')

    view().datatable_sort(table_id='stageorder', sort=sort_data(b, a))

    assert shown() == ['b', 'a']


def test_a_sort_for_a_table_the_view_does_not_have_is_a_bad_request():
    a, b = make('a', 'b')
    v = view()

    for table_id in ('other', None, ['stageorder']):
        with pytest.raises(BadRequest):
            v.datatable_sort(table_id=table_id, sort=sort_data(b, a))
    with pytest.raises(BadRequest):
        v.datatable_sort(sort=sort_data(b, a))
    assert shown() == ['a', 'b']


def test_a_sort_with_nothing_sent_writes_nothing():
    make('a', 'b')

    assert view().datatable_sort(table_id='stageorder') == 'reload_table'
    assert shown() == ['a', 'b']


class StageOrderByName(StageOrder):
    row_order = ('order', 'name')


def test_the_view_reads_a_drag_in_its_row_order():
    b, a = make('b', 'a')
    v = StageOrderByName()
    v.request = SimpleNamespace(user=None)
    v.tables = {}
    v.add_tables()

    v.datatable_sort(table_id='stageorderbyname', sort=sort_data(a, b))
    assert list(Stage.objects.values_list('order', flat=True)) == [0, 0]

    v.datatable_sort(table_id='stageorderbyname', sort=sort_data(b, a))
    assert shown(('order', 'name')) == ['b', 'a']


def test_a_drag_writes_only_the_rows_it_is_given():
    a, b, c = make('a', 'b', 'c')

    reorder(Stage, 'order', [[2, a.pk], [1, b.pk], [0, c.pk]], queryset=Stage.objects.exclude(name='c'))

    assert dict(Stage.objects.values_list('name', 'order')) == {'a': 2, 'b': 1, 'c': 0}
    Stage.objects.filter(name='c').update(order=5)
    reorder(Stage, 'order', [[0, c.pk]], queryset=Stage.objects.exclude(name='c'))
    assert Stage.objects.get(name='c').order == 5


class FirstTwoStages(StageOrder):
    """A table showing only some of the model's rows."""

    @staticmethod
    def setup_table(table):
        table.filter = {'name__in': ['a', 'b']}


class StagesBarOne(StageOrder):
    def view_filter(self, query, table):
        return query.exclude(name='c')


class NarrowedStages(StageOrder):
    def get_table_query(self, table, **kwargs):
        return table.get_query(**kwargs).exclude(name='c')


class ListedStages(FirstTwoStages):
    def get_table_query(self, table, **kwargs):
        return list(table.get_query(**kwargs))


class SlicedStages(StageOrder):
    def get_table_query(self, table, **kwargs):
        return table.get_query(**kwargs)[:2]


class CombinedStages(StageOrder):
    """A second column, so the union's sub-select is wider than the one column a pk__in may take."""

    @staticmethod
    def setup_table(table):
        table.add_columns('name')

    def get_table_query(self, table, **kwargs):
        query = table.get_query(**kwargs).order_by()
        return query.filter(name='a').union(query.filter(name='b'))


def built(view_class):
    v = view_class()
    v.request = SimpleNamespace(user=None)
    v.tables = {}
    v.add_tables()
    return v


@pytest.mark.parametrize('view_class', [FirstTwoStages, StagesBarOne, NarrowedStages, ListedStages,
                                        SlicedStages, CombinedStages])
def test_a_drag_naming_a_row_the_table_does_not_show_leaves_it_as_it_is(view_class):
    a, b, c = make('a', 'b', 'c')
    Stage.objects.filter(pk=c.pk).update(order=7)

    built(view_class).datatable_sort(table_id=view_class.__name__.lower(), sort=[[0, c.pk], [1, b.pk], [2, a.pk]])

    assert dict(Stage.objects.values_list('name', 'order')) == {'a': 2, 'b': 1, 'c': 7}


def test_a_drag_of_the_rows_the_table_shows_is_saved():
    a, b, c = make('a', 'b', 'c')

    built(FirstTwoStages).datatable_sort(table_id='firsttwostages', sort=sort_data(b, a))

    assert dict(Stage.objects.values_list('name', 'order')) == {'a': 1, 'b': 0, 'c': 0}


class EveryStageListed(StageOrder):
    """Hands the page every row, as a list."""

    def get_table_query(self, table, **kwargs):
        return list(table.get_query(**kwargs))


def test_a_drag_on_rows_a_view_hands_over_as_a_list_sends_only_the_posted_keys():
    """The posted ids are searched in the list here, so the list's other rows' keys never go to the database: a long
    list ran past the database's limit on parameters (SQLite's is 32,766)."""
    a, b = make('a', 'b')
    Stage.objects.bulk_create(Stage(name=f'more-{n}') for n in range(300))
    sizes = [0]

    def record(execute, sql, params, many, context):
        sizes.append(len(params or ()))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(record):
        built(EveryStageListed).datatable_sort(table_id='everystagelisted', sort=[[1, a.pk], [0, b.pk], [2, 'x']])

    assert dict(Stage.objects.filter(name__in=['a', 'b']).values_list('name', 'order')) == {'a': 0, 'b': 0}
    with connection.execute_wrapper(record):
        built(EveryStageListed).datatable_sort(table_id='everystagelisted', sort=[[1, a.pk], [0, b.pk]])

    assert dict(Stage.objects.filter(name__in=['a', 'b']).values_list('name', 'order')) == {'a': 1, 'b': 0}
    assert max(sizes) < 20


def test_a_drag_on_rows_a_view_hands_over_as_a_list_reads_keys_posted_as_text():
    """A page may post the keys as text (a UUID key always is): they are compared as the key field reads them."""
    a, b = make('a', 'b')

    built(EveryStageListed).datatable_sort(table_id='everystagelisted', sort=[[1, str(a.pk)], [0, str(b.pk)]])

    assert dict(Stage.objects.values_list('name', 'order')) == {'a': 1, 'b': 0}


@pytest.mark.parametrize('view_class', [StageOrder, EveryStageListed])
@pytest.mark.parametrize('pair', [[0], 5, None, {}, 'x', [2, 'x'], [2, float('inf')]])
def test_a_drag_with_a_pair_that_is_not_one_writes_nothing(view_class, pair):
    a, b = make('a', 'b')

    built(view_class).datatable_sort(table_id=view_class.__name__.lower(), sort=[[1, a.pk], [0, b.pk], pair])

    assert dict(Stage.objects.values_list('name', 'order')) == {'a': 0, 'b': 0}
