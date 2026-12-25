"""Online TV guides: where they may come from, which are used, and what an update does."""

import os
import time

from PyQt6.QtCore import QLocale, Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

try:
    from .a11y import announce_label, describe, explain
    from .core.guide_policy import SERVICES, guide_country, policy_of, read_log
    from .settings_widgets import Chip, ChipRow, ToggleSwitch
except ImportError:
    from a11y import announce_label, describe, explain
    from core.guide_policy import SERVICES, guide_country, policy_of, read_log
    from settings_widgets import Chip, ChipRow, ToggleSwitch

FOLLOW_MS = 1000
LOCATION_ROLE = Qt.ItemDataRole.UserRole


def country_name(code):
    """The country in the user's language, or its letters."""
    territory = QLocale.codeToTerritory('GB' if code == 'uk' else code.upper())
    if territory == QLocale.Country.AnyCountry:
        return code.upper()
    return QLocale.territoryToString(territory)


def when_words(stamp):
    return time.strftime('%d %b %H:%M', time.localtime(stamp)) if stamp else ''


class OnlineGuidesDialog(QDialog):
    """``features`` is the main window's ``direct``. An update is of ``source``, the playlist this was opened for, or None."""

    def __init__(self, features, source, parent=None):
        super().__init__(parent)
        self._features, self._host, self._source = features, features.host, source
        self._closed, self._busy, self._stamp = False, None, None
        self._feeds, self._searched = [], []
        self.setWindowTitle('Online Guides')
        self.setAccessibleName('Online Guides')
        self.setModal(True)
        self.setMinimumSize(560, 520)
        self.resize(700, 680)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        intro = QLabel('Channels without a guide from their provider get one from these free services. '
                       'They are asked for the guides of countries. Your channels and playlists are not sent.')
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.service_switches = {}
        for key, name, site, _begins in SERVICES:
            row = QHBoxLayout()
            link = QLabel(f'{name} · <a href="{site}">Website</a>')
            link.setOpenExternalLinks(True)
            link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            switch = self.service_switches[key] = ToggleSwitch(f'Use {name}')
            switch.toggled.connect(lambda on, key=key: self._service(key, on))
            row.addWidget(link, 1)
            row.addWidget(switch)
            layout.addLayout(row)

        self.guides_label = QLabel('Guides in use')
        font = self.guides_label.font()
        font.setBold(True)
        self.guides_label.setFont(font)
        layout.addSpacing(6)
        layout.addWidget(self.guides_label)
        self.guide_list = QTreeWidget()
        self.guide_list.setHeaderLabels(['Country', 'Guide', 'Channels', 'Size', 'Updated'])
        self.guide_list.setRootIsDecorated(False)
        self.guide_list.setUniformRowHeights(True)
        self.guide_list.setSortingEnabled(True)
        self.guide_list.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.guide_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.guide_list.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.guide_list.header().setStretchLastSection(True)
        describe(self.guide_list, 'Guides in use', 'With how many of your channels use each.')
        self.guide_list.itemSelectionChanged.connect(self._sync)
        layout.addWidget(self.guide_list, 1)
        row = QHBoxLayout()
        self.renew_btn = QPushButton('Update &This Guide')
        explain(self.renew_btn, 'Downloads the selected guide again')
        self.renew_btn.clicked.connect(self._renew)
        self.remove_btn = QPushButton('&Remove')
        explain(self.remove_btn, 'Stops using the selected guide, and does not add it again')
        self.remove_btn.clicked.connect(self._remove)
        self.restore_btn = QPushButton('&Allow Removed Guides')
        explain(self.restore_btn, 'Guides you removed can be found again')
        self.restore_btn.clicked.connect(self._restore)
        for button in (self.renew_btn, self.remove_btn, self.restore_btn):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        self.countries_label = QLabel('Countries to look in')
        self.countries_label.setFont(font)
        layout.addWidget(self.countries_label)
        self.country_chips = ChipRow('Countries to look in')
        layout.addWidget(self.country_chips)

        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        describe(self.progress_bar, 'Progress')
        row.addWidget(self.progress_bar, 1)
        self.stop_btn = QPushButton('&Stop')
        explain(self.stop_btn, 'Guides that were downloaded whole are kept')
        self.stop_btn.clicked.connect(lambda: (self._features.stop_guide(self._source), self._follow()))
        row.addWidget(self.stop_btn)
        layout.addLayout(row)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setMinimumHeight(150)
        describe(self.log_view, 'Log of guide updates')
        self.log_view.hide()
        layout.addWidget(self.log_view, 1)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.update_btn = box.addButton('&Update Now', QDialogButtonBox.ButtonRole.ActionRole)
        explain(self.update_btn, 'Looks for guides again and downloads those that are old')
        self.update_btn.clicked.connect(self._update)
        self.log_btn = box.addButton('Show &Log', QDialogButtonBox.ButtonRole.ActionRole)
        self.log_btn.setCheckable(True)
        explain(self.log_btn, 'What the last updates did, and what went wrong')
        self.log_btn.toggled.connect(self._show_log)
        self.copy_btn = box.addButton('&Copy Log', QDialogButtonBox.ButtonRole.ActionRole)
        explain(self.copy_btn, 'Copies it, to send with a bug report')
        self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        self.copy_btn.hide()
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

        self._show_policy()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow)
        self._timer.start(FOLLOW_MS)
        self._read()
        self._follow()

    # What there is

    def _read(self):
        """The guides, off the UI thread: the file can be large, and an update may hold it."""
        cache = self._host.guide_cache()

        def read():
            feeds, searched = self._features.epg.online()
            sizes = {}
            for location, *_rest in feeds:
                try:
                    sizes[location] = os.path.getsize(cache.file(location))
                except OSError:
                    continue
            return feeds, searched, sizes

        def shown(result, error):
            if self._closed:
                return
            if error is not None:
                announce_label(self.status_label, 'The guides could not be read. Try again in a moment.')
                return
            self._feeds, self._searched, sizes = result
            self._fill(sizes)
            self._show_countries()

        self._features.workers.apart(read, shown)

    def _fill(self, sizes):
        chosen = self._selected()
        self.guide_list.setSortingEnabled(False)
        self.guide_list.clear()
        for location, name, version, channels in self._feeds:
            country = guide_country(location)
            item = _Row([country_name(country) if country else '', name, f'{channels:,}',
                         f'{sizes[location] / 1e6:,.1f} MB' if location in sizes else '', when_words(version)])
            item.keys = (item.text(0), name, channels, sizes.get(location, 0), version)
            item.setData(0, LOCATION_ROLE, location)
            for column in (2, 3):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.guide_list.addTopLevelItem(item)
            if location == chosen:
                item.setSelected(True)
        self.guide_list.setSortingEnabled(True)
        total = sum(channels for _location, _name, _version, channels in self._feeds)
        self.guides_label.setText(f'Guides in use: {len(self._feeds)}, for {total:,} channels' if self._feeds else 'No online guides are in use')
        self._sync()

    def _show_policy(self):
        policy = policy_of(self._host.config)
        for key, switch in self.service_switches.items():
            switch.blockSignals(True)
            switch.setChecked(key in policy.services)
            switch.blockSignals(False)
        self._sync()

    def _show_countries(self):
        off = policy_of(self._host.config).countries
        codes = {*self._searched, *off, *(guide_country(location) for location, *_rest in self._feeds)} - {''}
        chips = []
        for code in sorted(codes, key=country_name):
            chip = Chip(country_name(code))
            chip.setChecked(code not in off)
            chip.toggled.connect(lambda on, code=code: self._country(code, on))
            chips.append(chip)
        self.countries_label.setVisible(bool(chips))
        self.country_chips.show_chips(chips)

    def _selected(self):
        items = self.guide_list.selectedItems()
        return items[0].data(0, LOCATION_ROLE) if items else None

    def _sync(self):
        chosen, busy = self._selected() is not None, bool(self._busy)
        finds = self._host.finds_guides()
        self.renew_btn.setEnabled(chosen and not busy and self._source is not None and finds)
        self.remove_btn.setEnabled(chosen and not busy)
        self.restore_btn.setVisible(bool(policy_of(self._host.config).removed))
        self.update_btn.setEnabled(self._source is not None and not busy and finds)
        for switch in self.service_switches.values():
            switch.setEnabled(not busy)
        self.country_chips.setEnabled(not busy)

    # An update

    def _follow(self):
        busy = self._source is not None and self._features.guide_updating(self._source)
        doing = self._features.guide_doing(self._source) if busy else None
        if busy:
            what, done, total = doing or ('Getting the program guide…', 0, 0)
            size = f' {done / 1e6:,.0f} of {total / 1e6:,.0f} MB' if total else f' {done / 1e6:,.0f} MB' if done else ''
            text = what + size
            if self.status_label.text() != text:
                # Not announced: it changes all the time.
                self.status_label.setText(text)
            self.progress_bar.setRange(0, 1000 if total else 0)
            self.progress_bar.setValue(round(1000 * done / total) if total else 0)
        if busy != self._busy:
            ended, self._busy = self._busy, busy
            self.progress_bar.setVisible(busy)
            self.stop_btn.setVisible(busy)
            if ended:
                self._read()
                announce_label(self.status_label, '')
            elif not busy:
                self._say_state()
            self._sync()
        if self.log_btn.isChecked() and (busy or self._stamp is None):
            self._read_log()

    def _say_state(self):
        if not self._host.finds_guides():
            announce_label(self.status_label, 'Finding guides is turned off. Turn it on in the Program Guide window of a playlist.')
        elif self._source is None:
            announce_label(self.status_label, 'Open a playlist to update its guides.')

    def _updated(self, problem):
        if self._closed:
            return
        self._follow()
        self._stamp = None
        announce_label(self.status_label, f'The guides could not be updated. {problem}' if problem else 'The guides are up to date.')

    def _update(self):
        self._features.update_guide(self._source, self._updated)
        self._follow()

    def _renew(self):
        location = self._selected()
        if location:
            self._features.renew_guide(self._source, location, self._updated)
            self._follow()

    # What is allowed

    def _save(self, **changes):
        policy = policy_of(self._host.config)
        saved = {'services': list(policy.services), 'removed': list(policy.removed), 'countries': list(policy.countries), **changes}
        self._host.set_online_guides(saved)
        return policy_of(self._host.config)

    def _apply(self, policy, wider):
        """Guides that are no longer allowed go now. With ``wider`` the next update looks everywhere again."""
        epg = self._features.epg

        def work():
            epg.drop_online(lambda location: not policy.allows(location))
            if wider:
                epg.search_again()

        def done(_result, error):
            if self._closed:
                return
            if error is not None:
                announce_label(self.status_label, 'The change is saved, and takes effect with the next update.')
            elif wider and self._source is not None:
                announce_label(self.status_label, 'Click Update Now to look for more guides.')
            self._read()
            if self._source is not None:
                self._features.guide_changed(self._source)

        self._sync()
        self._features.workers.in_turn(work, done)

    def _service(self, key, on):
        services = [item for item in policy_of(self._host.config).services if item != key]
        self._apply(self._save(services=[*services, key] if on else services), on)

    def _country(self, code, on):
        countries = [item for item in policy_of(self._host.config).countries if item != code]
        self._apply(self._save(countries=countries if on else [*countries, code]), on)

    def _remove(self):
        location = self._selected()
        if not location:
            return
        name = next((name for address, name, *_rest in self._feeds if address == location), 'this guide')
        answer = QMessageBox.question(
            self, 'Remove Guide?', f'Stop using {name}? Channels that use it lose their programs, unless another guide has them.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            # With the next update another guide may take its place.
            self._apply(self._save(removed=[*policy_of(self._host.config).removed, location]), True)

    def _restore(self):
        self._apply(self._save(removed=[]), True)

    # The log

    def _show_log(self, on):
        self.log_view.setVisible(on)
        self.copy_btn.setVisible(on)
        self.log_btn.setText('Hide &Log' if on else 'Show &Log')
        if on:
            self._stamp = None
            self._read_log()

    def _read_log(self):
        path = self._features.guide_log

        def shown(text, _error):
            if self._closed or text is None or text == self._stamp:
                return
            self._stamp = text
            bar = self.log_view.verticalScrollBar()
            at_end = bar.value() >= bar.maximum() - 4
            self.log_view.setPlainText(text or 'No guide was updated yet.')
            if at_end:
                bar.setValue(bar.maximum())

        self._features.workers.apart(lambda: read_log(path), shown)

    def done(self, result):
        self._closed = True
        self._timer.stop()
        super().done(result)


class _Row(QTreeWidgetItem):
    """Sorted by what a column stands for and not by its text."""

    keys = ()

    def __lt__(self, other):
        column = self.treeWidget().sortColumn() if self.treeWidget() is not None else 0
        return self.keys[column] < other.keys[column]
