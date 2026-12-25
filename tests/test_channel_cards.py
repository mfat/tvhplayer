"""The channel list as cards: name, logo, times, and the programmes on now and next."""

import time

from test_channel_rows import _view
from test_pyqt6_ui import _make_player, _settle

from tvhplayer.channel_view import _ACCESSIBLE_DESCRIPTION, CARD_ROLE, COL_NAME, COL_NOW, card_height, row_height
from tvhplayer.core.channel_info import NowNext, channel_list_options
from tvhplayer.core.models import Channel, EpgEvent


def _programmes(now, first='Evening Report', second='Weather'):
    return NowNext(EpgEvent(start=now - 600, stop=now + 600, title=first),
                   EpgEvent(start=now + 600, stop=now + 1200, title=second))


def test_cards_are_the_default_and_a_saved_table_stays():
    assert channel_list_options(None)['table'] is False
    assert channel_list_options({'columns': {'next': True}})['columns']['next'] is True
    assert channel_list_options({'table': True})['table'] is True


def test_cards_grow_with_the_row_size_and_have_a_gap():
    app, model, view, _ = _view([Channel(uuid='a', name='A', number=1)])
    spacing = view.fontMetrics().lineSpacing()
    heights = []
    for density in ('compact', 'comfortable', 'spacious'):
        view.set_row_style(density, False, cards=True)
        heights.append(view.rowHeight(0))
        assert heights[-1] == card_height(density, spacing)
    assert heights == sorted(heights) and len(set(heights)) == 3
    assert not view.showGrid() and view.property('cards')
    view.set_row_style('comfortable', False)
    assert view.rowHeight(0) == row_height('comfortable', spacing) and view.showGrid()


def test_a_card_says_what_is_on_now_and_next():
    now = int(time.time())
    app, model, view, delegate = _view([Channel(uuid='a', name='A', number=1), Channel(uuid='b', name='B', number=2)])
    model.cards = delegate.cards = True
    model.set_programmes({'a': _programmes(now)}, True, fetched=True)
    model.set_marks(None, {'b'})
    current, following, recording = model.index(0, COL_NAME).data(CARD_ROLE)
    assert (current.title, following.title, recording) == ('Evening Report', 'Weather', False)
    # Nothing known about the second one, which is being recorded.
    assert model.index(1, COL_NAME).data(CARD_ROLE) == (None, None, True)
    spoken = model.index(0, COL_NAME).data(_ACCESSIBLE_DESCRIPTION)
    assert 'Now: Evening Report' in spoken and 'Next: Weather' in spoken
    # A programme that ended while no newer one is known is not on now.
    model.set_programmes({'a': NowNext(EpgEvent(start=now - 900, stop=now - 5, title='Over'), None)}, True)
    assert model.index(0, COL_NAME).data(CARD_ROLE)[0] is None


def test_cards_draw_at_any_width_with_anything_missing():
    now = int(time.time())
    channels = [Channel(uuid='a', name='A very long name of a channel ' * 4, number=1), Channel(uuid='b', name='', number=0)]
    app, model, view, delegate = _view(channels)
    model.cards = delegate.cards = delegate.numbers = True
    view.set_row_style('comfortable', False, cards=True)
    model.set_programmes({'a': NowNext(EpgEvent(start=0, stop=0, title='No times ' * 20),
                                       EpgEvent(start=now, stop=0, title='Next ' * 40))}, True, fetched=True)
    model.set_failed({'b'})
    for width in (40, 120, 700):
        view.resize(width, 200)
        view.setColumnWidth(COL_NAME, width)
        view.selectRow(0)
        assert not view.grab().isNull()


def test_a_search_finds_programmes_and_follows_what_is_on():
    now = int(time.time())
    app, model, _view_, _ = _view([Channel(uuid=key, name=key.upper(), number=n) for n, key in enumerate('abc', 1)])
    names = lambda: [model.channel_at(row).name for row in range(model.rowCount())]
    model.set_programmes({'a': _programmes(now), 'b': _programmes(now, 'Golf', 'Evening Report')}, True, fetched=True)
    model.set_filter('evening')
    assert names() == ['A', 'B']
    model.set_programmes({'c': _programmes(now)}, True, fetched=True)
    assert names() == ['C']
    model.set_filter('')
    assert names() == ['A', 'B', 'C']


def test_the_window_shows_cards_and_a_table_when_asked(monkeypatch, tmp_path):
    app, ui, window, _player = _make_player(monkeypatch, tmp_path, cards=True)
    try:
        window._channels = [ui.Channel(uuid='b', name='Beta', number=1), ui.Channel(uuid='a', name='Alpha', number=2)]
        window._fill_channel_rows()
        window._show_channel_list()
        window.resize(1180, 680)
        window.show()
        _settle(app)
        table, header = window.channel_list, window.channel_list.horizontalHeader()
        names = lambda: [window.channel_model.channel_at(row).name for row in range(2)]
        assert header.isHidden() and header.isSectionHidden(COL_NOW) and window._wants_now_next()
        assert header.sectionSize(COL_NAME) == table.viewport().width()
        window.splitter.setSizes([520, 500, 0])
        _settle(app)
        assert header.sectionSize(COL_NAME) == table.viewport().width()
        # The columns chosen earlier are there again in the table.
        window._channel_option_actions['table'].setChecked(True)
        assert not header.isHidden() and not header.isSectionHidden(COL_NOW)
        table.sortByColumn(COL_NAME, ui.Qt.SortOrder.AscendingOrder)
        assert names() == ['Alpha', 'Beta']
        window._channel_option_actions['table'].setChecked(False)
        assert header.isHidden() and names() == ['Beta', 'Alpha']
        assert window.config_store.load()['channel_list']['table'] is False
    finally:
        window.close()
        app.processEvents()


def test_a_renamed_or_new_channel_is_found_by_its_new_name():
    app, model, _view_, _ = _view([Channel(uuid=key, name=key.upper() * 3, number=n) for n, key in enumerate('ab', 1)])
    names = lambda: [model.channel_at(row).name for row in range(model.rowCount())]
    model.set_filter('aaa')
    assert names() == ['AAA']
    model.set_channels([Channel(uuid='a', name='News', number=1), Channel(uuid='b', name='aaa bbb', number=2)])
    assert names() == ['aaa bbb']
    model.set_filter('news')
    assert names() == ['News']


def test_a_search_leaves_out_channels_the_server_removed():
    app, model, _view_, _ = _view([Channel(uuid=key, name=f'News {key}', number=n) for n, key in enumerate('abc', 1)])
    names = lambda: [model.channel_at(row).name for row in range(model.rowCount())]
    model.update_channels({'b': None})
    model.set_filter('news')
    assert names() == ['News a', 'News c']
    model.update_channels({'d': Channel(uuid='d', name='More news', number=4), 'a': Channel(uuid='a', name='Old', number=1)})
    assert sorted(names()) == ['More news', 'News c']
