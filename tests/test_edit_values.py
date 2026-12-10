"""A row edit made with a select - a ``ChoiceColumn``'s choices, or the rows a foreign key can point to - saves only a
value the select offers.

The page sends the cell back as ``[value, text]``, the value as its option carries it. It is matched to one of the
select's options and that choice's own value is saved; a value no option has, or a cell that is not a pair, is refused
and nothing is saved.
"""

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

import json  # noqa: E402

from ajax_helpers.mixins import AjaxHelpers  # noqa: E402
from django import forms  # noqa: E402
from django.contrib.auth.models import AnonymousUser  # noqa: E402
from django.core.exceptions import BadRequest  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, models  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from django_datatables.columns import ChoiceColumn, ColumnBase  # noqa: E402
from django_datatables.datatables import DatatableView  # noqa: E402

POSITIONS = ((0, 'Goal'), (1, 'Back'), (2, 'Forward'))


class Team(models.Model):
    name = models.CharField(max_length=20)

    class Meta:
        app_label = 'django_datatables'


class Player(models.Model):
    name = models.CharField(max_length=20)
    position = models.IntegerField(null=True, choices=POSITIONS)
    team = models.ForeignKey(Team, null=True, on_delete=models.CASCADE)

    class Meta:
        app_label = 'django_datatables'


@pytest.fixture
def teams():
    call_command('migrate', verbosity=0)
    with connection.schema_editor() as editor:
        editor.create_model(Team)
        editor.create_model(Player)
    made = {name: Team.objects.create(name=name) for name in ('Ash', 'Alder', 'Birch')}
    yield made
    with connection.schema_editor() as editor:
        editor.delete_model(Player)
        editor.delete_model(Team)


@pytest.fixture
def player(teams):
    return Player.objects.create(name='Pat', position=1, team=teams['Ash'])


class Players(AjaxHelpers, DatatableView):
    """Each player's position and team edited in place, with a select: the position's field has choices, so its
    column is a ``ChoiceColumn``, and the team's select offers every team."""

    model = Player
    ajax_commands = ['row']

    @staticmethod
    def setup_table(table):
        table.edit_fields = ['position', 'team__name']
        table.add_columns('id', 'position', 'team__name')


def page(view_class=Players):
    built = view_class()
    built.request = RequestFactory().post('/')
    built.request.user = AnonymousUser()
    built.add_tables()
    return built


POSITION, TEAM = 1, 2


def edit(player, column, cell, view_class=Players):
    """Post an edit of one cell as the page does: the whole row, with the edited cell as ``cell``."""
    row = [player.pk, [str(player.position), ''], [str(player.team_id), '']]
    row[column] = cell
    return page(view_class).row_edit(table_id=view_class.__name__.lower(), row_no=f'i{player.pk}', changed=[column],
                                     row_data=json.dumps(row))


def fresh(player):
    return Player.objects.values_list('position', 'team_id').get(pk=player.pk)


def test_a_choice_the_select_offers_is_saved(player):
    response = edit(player, POSITION, ['2', 'Forward'])

    assert json.loads(response.content)[0]['function'] == 'refresh_row'
    assert fresh(player) == (2, player.team_id)


@pytest.mark.parametrize('value', ['99', 99, '-1', '1.0', 'Back', '', None, True, [1], {'1': 1}])
def test_a_choice_the_select_does_not_offer_is_refused(player, value):
    with pytest.raises(BadRequest):
        edit(player, POSITION, [value, 'Forward'])

    assert fresh(player) == (1, player.team_id)


@pytest.mark.parametrize('cell', ['2', 2, [], {'0': '2'}, None])
def test_a_choice_cell_that_is_not_a_value_and_its_text_is_refused(player, cell):
    """The page sends a select's cell as ``[value, text]``; read as one, the first character of ``'2'`` was saved."""
    with pytest.raises(BadRequest):
        edit(player, POSITION, cell)

    assert fresh(player) == (1, player.team_id)


class PlayersWithNoPosition(Players):
    """The position's choices given to the column, one of them ``None``."""

    @staticmethod
    def setup_table(table):
        table.edit_fields = ['position', 'team__name']
        table.add_columns('id', ChoiceColumn(column_name='position', field='position', table=table,
                                             choices=POSITIONS + ((None, 'Unassigned'),)), 'team__name')


def test_the_choice_itself_is_saved_rather_than_the_text_its_option_carries(player):
    """A ``None`` choice's option carries ``''``, which the field could not save."""
    edit(player, POSITION, ['', 'Unassigned'], view_class=PlayersWithNoPosition)

    assert fresh(player) == (None, player.team_id)


def test_a_choice_column_that_drew_no_select_saves_nothing(player):
    """A column made with no table (or one whose table did not list it in ``edit_fields``) draws no select, so it
    offers no choice to save."""
    column = ChoiceColumn(column_name='position', field='position', choices=POSITIONS)

    with pytest.raises(BadRequest):
        column.alter_object(player, ['2', 'Forward'])

    assert fresh(player) == (1, player.team_id)


def test_a_team_the_select_offers_is_saved(player, teams):
    edit(player, TEAM, [str(teams['Birch'].pk), 'Birch'])

    assert fresh(player) == (1, teams['Birch'].pk)


@pytest.mark.parametrize('value', ['999', 999, 'x', '', None, '1.5', [1]])
def test_a_team_the_select_does_not_offer_is_refused(player, value):
    with pytest.raises(BadRequest):
        edit(player, TEAM, [value, 'Birch'])

    assert fresh(player) == (1, player.team_id)


@pytest.mark.parametrize('cell', [lambda team: str(team.pk), lambda team: team.pk, lambda team: [], lambda team: None],
                         ids=['bare id', 'bare number', 'empty', 'none'])
def test_a_team_cell_that_is_not_an_id_and_its_text_is_refused(player, teams, cell):
    """The page sends a select's cell as ``[id, text]``; read as one, a bare id's first character was saved."""
    with pytest.raises(BadRequest):
        edit(player, TEAM, cell(teams['Birch']))

    assert fresh(player) == (1, teams['Ash'].pk)


class SomeTeamsColumn(ColumnBase):
    """Offers only the teams whose name starts with an A."""

    def setup_edit(self):
        super().setup_edit()
        self.options.update(self.dropdown_edit(
            list(self.model.objects.filter(name__startswith='A').values_list('id', 'name'))))


class PlayersInSomeTeams(Players):
    @staticmethod
    def setup_table(table):
        table.edit_fields = ['position', 'team__name']
        table.add_columns('id', 'position',
                          SomeTeamsColumn(column_name='team__name', field='name', model=Team, table=table))


def test_a_team_left_out_of_a_narrowed_select_is_refused(player, teams):
    with pytest.raises(BadRequest):
        edit(player, TEAM, [str(teams['Birch'].pk), 'Birch'], view_class=PlayersInSomeTeams)

    assert fresh(player) == (1, teams['Ash'].pk)


def test_a_team_a_narrowed_select_offers_is_saved(player, teams):
    edit(player, TEAM, [str(teams['Alder'].pk), 'Alder'], view_class=PlayersInSomeTeams)

    assert fresh(player) == (1, teams['Alder'].pk)


class FormFieldTeamsColumn(ColumnBase):
    """Offers the teams a form field lists, whose options carry each team along with its key."""

    def setup_edit(self):
        super().setup_edit()
        self.options.update(self.dropdown_edit(
            forms.ModelChoiceField(queryset=self.model.objects.filter(name__startswith='A'), required=False).choices))


class PlayersInFormFieldTeams(Players):
    @staticmethod
    def setup_table(table):
        table.edit_fields = ['position', 'team__name']
        table.add_columns('id', 'position',
                          FormFieldTeamsColumn(column_name='team__name', field='name', model=Team, table=table))


def test_a_team_a_form_fields_choices_offer_is_saved(player, teams):
    edit(player, TEAM, [str(teams['Alder'].pk), 'Alder'], view_class=PlayersInFormFieldTeams)

    assert fresh(player) == (1, teams['Alder'].pk)


def test_a_form_fields_blank_choice_saves_no_team(player, teams):
    edit(player, TEAM, ['', '---------'], view_class=PlayersInFormFieldTeams)

    assert fresh(player) == (1, None)


def test_a_team_left_out_of_a_form_fields_choices_is_refused(player, teams):
    with pytest.raises(BadRequest):
        edit(player, TEAM, [str(teams['Birch'].pk), 'Birch'], view_class=PlayersInFormFieldTeams)

    assert fresh(player) == (1, teams['Ash'].pk)


class Position(models.IntegerChoices):
    GOAL = 0, 'Goal'
    BACK = 1, 'Back'
    FORWARD = 2, 'Forward'


def players_offering(choices):
    """A view whose position column draws its select from ``choices``, in whatever form ``Select`` takes them."""

    class OfferingColumn(ChoiceColumn):
        def setup_edit(self):
            super().setup_edit()
            self.options.update(self.dropdown_edit(choices))

    class PlayersOffering(Players):
        @staticmethod
        def setup_table(table):
            table.edit_fields = ['position', 'team__name']
            table.add_columns('id', OfferingColumn(column_name='position', field='position', table=table,
                                                   choices=POSITIONS), 'team__name')

    return PlayersOffering


@pytest.mark.parametrize('choices', [dict(POSITIONS), Position, lambda: POSITIONS],
                         ids=['mapping', 'choices class', 'callable'])
def test_a_select_drawn_from_choices_in_any_form_select_takes_saves_one_of_them(player, choices):
    view_class = players_offering(choices)

    edit(player, POSITION, ['2', 'Forward'], view_class=view_class)
    assert fresh(player) == (2, player.team_id)

    with pytest.raises(BadRequest):
        edit(player, POSITION, ['99', 'Forward'], view_class=view_class)
    assert fresh(player) == (2, player.team_id)


GROUPED_POSITIONS = (('Defence', ((0, 'Goal'), (1, 'Back'))), (2, 'Forward'))


class PlayersInGroupedPositions(Players):
    @staticmethod
    def setup_table(table):
        table.edit_fields = ['position', 'team__name']
        table.add_columns('id', ChoiceColumn(column_name='position', field='position', table=table,
                                             choices=GROUPED_POSITIONS), 'team__name')


@pytest.mark.parametrize('value, saved', [('0', 0), ('2', 2)])
def test_an_option_of_a_grouped_select_is_saved(player, value, saved):
    edit(player, POSITION, [value, ''], view_class=PlayersInGroupedPositions)

    assert fresh(player) == (saved, player.team_id)


def test_a_groups_label_is_not_an_option(player):
    with pytest.raises(BadRequest):
        edit(player, POSITION, ['Defence', ''], view_class=PlayersInGroupedPositions)

    assert fresh(player) == (1, player.team_id)


class PlayersByGroupedName(Players):
    """The name, a text field, edited with a select whose options are grouped."""

    @staticmethod
    def setup_table(table):
        table.edit_fields = ['name']
        table.add_columns('id', ChoiceColumn(
            column_name='name', field='name', table=table,
            choices=(('Starters', (('Pat', 'Pat'), ('Sam', 'Sam'))), ('Lee', 'Lee'))))


def name_of(player):
    return Player.objects.values_list('name', flat=True).get(pk=player.pk)


class PlayersNamedAfterTeams(Players):
    """The name, a text field, edited with a select from a form field that keys each team by its name, not its pk."""

    @staticmethod
    def setup_table(table):
        table.edit_fields = ['name']
        table.add_columns('id', ChoiceColumn(
            column_name='name', field='name', table=table,
            choices=forms.ModelChoiceField(queryset=Team.objects.order_by('pk'), to_field_name='name').choices))


def test_a_form_fields_choice_saves_the_field_it_is_keyed_by(player, teams):
    edit(player, POSITION, ['Alder', ''], view_class=PlayersNamedAfterTeams)
    assert name_of(player) == 'Alder'

    with pytest.raises(BadRequest):
        edit(player, POSITION, [str(teams['Birch'].pk), ''], view_class=PlayersNamedAfterTeams)
    assert name_of(player) == 'Alder'


def test_a_text_choice_in_a_group_is_saved_and_the_groups_label_is_not(player):
    edit(player, POSITION, ['Sam', 'Sam'], view_class=PlayersByGroupedName)
    assert name_of(player) == 'Sam'

    with pytest.raises(BadRequest):
        edit(player, POSITION, ['Starters', ''], view_class=PlayersByGroupedName)
    assert name_of(player) == 'Sam'


def players_with_own_select(keeps_choices):
    """A view whose position column draws its select itself rather than through ``dropdown_edit``; one that sets
    ``edit_choices`` to the choices it draws, or one that does not."""

    class OwnSelectColumn(ChoiceColumn):
        def dropdown_edit(self, choices):
            if keeps_choices:
                self.edit_choices = list(choices)
            return {'field_array': True, 'input_html': '<select></select>', 'edit_options': {}}

    class PlayersWithOwnSelect(Players):
        @staticmethod
        def setup_table(table):
            table.edit_fields = ['position', 'team__name']
            table.add_columns('id', OwnSelectColumn(column_name='position', field='position', table=table,
                                                    choices=POSITIONS), 'team__name')

    return PlayersWithOwnSelect


def test_a_column_that_draws_its_own_select_saves_what_it_keeps_in_edit_choices(player):
    edit(player, POSITION, ['2', 'Forward'], view_class=players_with_own_select(keeps_choices=True))

    assert fresh(player) == (2, player.team_id)


def test_a_column_that_draws_its_own_select_and_keeps_no_choices_saves_nothing(player):
    with pytest.raises(BadRequest):
        edit(player, POSITION, ['2', 'Forward'], view_class=players_with_own_select(keeps_choices=False))

    assert fresh(player) == (1, player.team_id)
