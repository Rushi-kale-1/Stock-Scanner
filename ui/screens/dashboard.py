"""Daily research checklist and consistency dashboard."""
from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo
from datetime import datetime

from PySide6.QtCore import QDate, QTimer, Signal, Qt
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (QCalendarWidget, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget, QFrame)

from config import user_prefs
from data import research, research_holidays
from ui.workers import run_task
from ui.widgets import StatCard


def today():
    return datetime.now(ZoneInfo('Asia/Kolkata')).date()


class ActivityDialog(QDialog):
    def __init__(self, parent, activity=None):
        super().__init__(parent)
        self.setWindowTitle('Research activity')
        activity = activity or {}
        form = QFormLayout(self)
        self.name = QLineEdit(activity.get('name', ''))
        form.addRow('Activity', self.name)
        self.schedule = QComboBox()
        for label, value in [('NSE trading days', 'trading'), ('Every day', 'daily'), ('Weekdays', 'weekdays'), ('Weekends', 'weekends'), ('Selected days', 'custom')]:
            self.schedule.addItem(label, value)
        self.schedule.setCurrentIndex(max(0, self.schedule.findData(activity.get('schedule', 'trading'))))
        form.addRow('Repeat', self.schedule)
        day_row = QHBoxLayout()
        self.days = []
        for i, name in enumerate(['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']):
            box = QCheckBox(name)
            box.setChecked(i in activity.get('days', []))
            day_row.addWidget(box)
            self.days.append(box)
        form.addRow('Selected days', day_row)
        self.schedule.currentIndexChanged.connect(self._update_days)
        self._update_days()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _update_days(self):
        for box in self.days:
            box.setEnabled(self.schedule.currentData() == 'custom')

    def accept(self):
        if not self.name.text().strip() or (self.schedule.currentData() == 'custom' and not any(x.isChecked() for x in self.days)):
            QMessageBox.warning(self, 'Activity', 'Enter a name and select at least one day for a custom schedule.')
            return
        super().accept()


class DashboardScreen(QWidget):
    open_scan = Signal(str)

    def __init__(self):
        super().__init__()
        self._sync_busy = False
        self._holiday_busy = False
        self._holiday_message = ''
        self._last_day = today()
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel('Research dashboard')
        title.setObjectName('pageTitle')
        heading.addWidget(title)
        subtitle = QLabel('Build a consistent research routine, one day at a time.')
        subtitle.setObjectName('dim')
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)
        manage = QPushButton('Manage activities')
        manage.clicked.connect(self.manage)
        header.addWidget(manage)
        add = QPushButton('+  Add activity')
        add.setObjectName('primary')
        add.clicked.connect(self.add_activity)
        header.addWidget(add)
        settings = QPushButton('Settings ▾')
        menu = QMenu(settings)
        menu.addAction('Connect Google Sheet', self.configure_sync)
        menu.addAction('Sync now', self.sync)
        menu.addSeparator()
        menu.addAction('NSE holidays', self.import_holidays)
        settings.setMenu(menu)
        header.addWidget(settings)
        root.addLayout(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.today_card = StatCard('Today')
        self.consistency_card = StatCard('Last 30 days')
        self.streak_card = StatCard('Current streak')
        for card in (self.today_card, self.consistency_card, self.streak_card):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        columns = QHBoxLayout()
        columns.setSpacing(14)
        checklist = QFrame()
        checklist.setObjectName('card')
        checklist_layout = QVBoxLayout(checklist)
        checklist_layout.setContentsMargins(18, 18, 18, 18)
        checklist_layout.setSpacing(10)
        checklist_title = QLabel('DAILY CHECKLIST')
        checklist_title.setObjectName('cardTitle')
        checklist_layout.addWidget(checklist_title)
        self.day_label = QLabel()
        self.day_label.setObjectName('sectionTitle')
        checklist_layout.addWidget(self.day_label)
        self.day_progress = QLabel()
        self.day_progress.setObjectName('dim')
        checklist_layout.addWidget(self.day_progress)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setStyleSheet('QProgressBar{background:#303744;border:0;border-radius:3px} QProgressBar::chunk{background:#4589ff;border-radius:3px}')
        checklist_layout.addWidget(self.progress_bar)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.rows = QWidget()
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 8, 0, 0)
        self.rows_layout.setSpacing(8)
        scroll.setWidget(self.rows)
        checklist_layout.addWidget(scroll, 1)
        columns.addWidget(checklist, 5)

        history = QFrame()
        history.setObjectName('card')
        history_layout = QVBoxLayout(history)
        history_layout.setContentsMargins(18, 18, 18, 18)
        history_layout.setSpacing(10)
        history_title = QLabel('CONSISTENCY')
        history_title.setObjectName('cardTitle')
        history_layout.addWidget(history_title)
        history_heading = QLabel('Your research calendar')
        history_heading.setObjectName('sectionTitle')
        history_layout.addWidget(history_heading)
        history_hint = QLabel('Select a date to review or update your checklist.')
        history_hint.setObjectName('dim')
        history_hint.setWordWrap(True)
        history_layout.addWidget(history_hint)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setMinimumHeight(230)
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        weekend_format = QTextCharFormat()
        weekend_format.setForeground(QColor('#aab3c3'))
        for weekday in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(weekday, weekend_format)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setSelectedDate(QDate(today().year, today().month, today().day))
        self.calendar.selectionChanged.connect(self.render)
        self.calendar.currentPageChanged.connect(lambda _year, _month: self.render())
        history_layout.addWidget(self.calendar)
        legend = QLabel('<span style="color:#55c78c">●</span> Complete   <span style="color:#e69a42">●</span> Partial   <span style="color:#e26565">●</span> Incomplete')
        legend.setObjectName('dim')
        history_layout.addWidget(legend)
        history_layout.addStretch()
        breakdown_title = QLabel('LAST 30 DAYS BY ACTIVITY')
        breakdown_title.setObjectName('cardTitle')
        history_layout.addWidget(breakdown_title)
        self.breakdown = QLabel()
        self.breakdown.setObjectName('dim')
        self.breakdown.setWordWrap(True)
        history_layout.addWidget(self.breakdown)
        columns.addWidget(history, 4)
        root.addLayout(columns, 1)
        self.status = QLabel()
        self.status.setObjectName('dim')
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.render()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._periodic)
        self.timer.start(60000)
        QTimer.singleShot(1000, self._startup)

    def _startup(self):
        self.refresh_holidays()
        self.sync()

    def _periodic(self):
        if today() != self._last_day:
            self._last_day = today()
            self.refresh_holidays()
        self.render()
        self.sync()

    def update_overview(self, _data):
        self.render()

    def selected_day(self):
        return self.calendar.selectedDate().toPython()

    def render(self):
        events = research.read_events()
        day = self.selected_day()
        done, total, _days, details = research.summary(events, today())
        td = research.day_rows(events, today())
        eligible = [c for _, c in td if c['status'] != 'skipped']
        now_done = sum(c['status'] == 'done' for c in eligible)
        percent = f'{round(100 * done / total)}%' if total else '—'
        self.today_card.set(f'{now_done} / {len(eligible)}', 'activities completed')
        self.consistency_card.set(percent, f'{done} of {total} scheduled activities')
        streak = research.streak(events, today())
        self.streak_card.set(str(streak), 'completed scheduled days')
        self.day_label.setText(day.strftime('%A, %d %B %Y'))
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        rows = research.day_rows(events, day)
        active_checks = [c for _, c in rows if c['status'] != 'skipped']
        complete = sum(c['status'] == 'done' for c in active_checks)
        self.day_progress.setText(f'{complete} of {len(active_checks)} completed' if active_checks else 'Nothing scheduled for this day')
        self.progress_bar.setRange(0, max(len(active_checks), 1))
        self.progress_bar.setValue(complete)
        if not rows:
            empty = QLabel('There are no activities scheduled for this date.')
            empty.setObjectName('dim')
            empty.setWordWrap(True)
            self.rows_layout.addWidget(empty)
        for activity, check in rows:
            line = QFrame()
            line.setStyleSheet('QFrame { background: #1f2631; border: 1px solid #303947; border-radius: 8px; } QFrame QWidget { border: none; background: transparent; }')
            layout = QHBoxLayout(line)
            layout.setContentsMargins(12, 8, 12, 8)
            box = QCheckBox(activity['name'])
            box.setChecked(check['status'] == 'done')
            box.setEnabled(day <= today())
            box.toggled.connect(lambda checked, a=activity, c=check, d=day: self.set_check(a, d, 'done' if checked else 'pending', c.get('note', '')))
            layout.addWidget(box, 1)
            skip = QPushButton('Skipped' if check['status'] == 'skipped' else 'Skip')
            skip.setEnabled(day <= today())
            skip.clicked.connect(lambda _=False, a=activity, c=check, d=day: self.set_check(a, d, 'pending' if c['status'] == 'skipped' else 'skipped', c.get('note', '')))
            layout.addWidget(skip)
            note = QPushButton('Note ●' if check.get('note') else 'Note')
            note.setEnabled(day <= today())
            note.clicked.connect(lambda _=False, a=activity, c=check, d=day: self.note(a, c, d))
            layout.addWidget(note)
            self.rows_layout.addWidget(line)
        self.rows_layout.addStretch()
        self.breakdown.setText('\n'.join(f'{name}   {done} / {total}' for name, done, total in details) or 'Your activity totals will appear here.')
        # Include adjacent days shown in the calendar grid, and never mark future days missed.
        for qdate in list(self.calendar.dateTextFormat()):
            self.calendar.setDateTextFormat(qdate, QTextCharFormat())
        first = date(self.calendar.yearShown(), self.calendar.monthShown(), 1)
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        d = first - timedelta(days=6)
        while d <= min(last + timedelta(days=6), today()):
            checks = [check for _, check in research.day_rows(events, d) if check['status'] != 'skipped']
            if checks:
                complete = sum(check['status'] == 'done' for check in checks)
                fmt = QTextCharFormat()
                fmt.setBackground(QColor('#1d754d' if complete == len(checks) else '#bd6b16' if complete else '#a33131'))
                fmt.setForeground(QColor('#ffffff'))
                self.calendar.setDateTextFormat(QDate(d.year, d.month, d.day), fmt)
            d += timedelta(days=1)
        configured = bool(user_prefs.get('research_sheet_id') and user_prefs.get('research_credentials'))
        warning = '' if research_holidays.known(day.year) else f'  |  {day.year} NSE holidays not verified; trading days are provisional.'
        with research.connect() as db:
            pending = db.execute('SELECT COUNT(*) FROM events WHERE synced=0').fetchone()[0]
        self.status.setText(('Google Sheet connected' if configured else 'Local only — connect Google Sheet to enable sync') + f'  |  {pending} changes waiting to sync' + warning + self._holiday_message)

    def add_activity(self):
        dialog = ActivityDialog(self)
        if dialog.exec():
            research.save_activity(dialog.name.text(), dialog.schedule.currentData(), [i for i, b in enumerate(dialog.days) if b.isChecked()], effective=today())
            self.render()
            self.sync()

    def manage(self):
        activities, _ = research.state(research.read_events(), today())
        items = list(activities.values())
        if not items:
            QMessageBox.information(self, 'Activities', 'Add an activity first.')
            return
        labels = [a['name'] + (' (archived)' if not a['active'] else '') for a in items]
        chosen, ok = QInputDialog.getItem(self, 'Manage activities', 'Choose an activity:', labels, 0, False)
        if not ok:
            return
        activity = items[labels.index(chosen)]
        choice, ok = QInputDialog.getItem(self, 'Manage activity', 'Action:', ['Edit', 'Archive' if activity['active'] else 'Restore'], 0, False)
        if not ok:
            return
        if choice == 'Edit':
            dialog = ActivityDialog(self, activity)
            if not dialog.exec():
                return
            research.save_activity(dialog.name.text(), dialog.schedule.currentData(), [i for i, b in enumerate(dialog.days) if b.isChecked()], activity['activity_id'], activity['active'], today())
        else:
            research.save_activity(activity['name'], activity['schedule'], activity['days'], activity['activity_id'], not activity['active'], today())
        self.render()
        self.sync()

    def set_check(self, activity, day, status, note):
        research.save_check(activity['activity_id'], day, status, note)
        self.render()
        self.sync()

    def note(self, activity, check, day):
        text, ok = QInputDialog.getMultiLineText(self, 'Research note', activity['name'], check.get('note', ''))
        if ok:
            self.set_check(activity, day, check['status'], text)

    def configure_sync(self):
        sheet, ok = QInputDialog.getText(self, 'Google Sheets', 'Spreadsheet ID (from the sheet URL):', text=user_prefs.get('research_sheet_id') or '')
        if not ok or not sheet.strip():
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Select Google service-account JSON key', '', 'JSON files (*.json)')
        if not path:
            return
        user_prefs.set('research_sheet_id', sheet.strip())
        user_prefs.set('research_credentials', path)
        self.render()
        self.sync()

    def sync(self):
        sheet, key = user_prefs.get('research_sheet_id'), user_prefs.get('research_credentials')
        if not sheet or not key or self._sync_busy:
            return
        self._sync_busy = True
        run_task(lambda _p: research.sync_sheet(sheet, key), on_done=self._sync_done, on_error=self._sync_error)

    def _sync_done(self, _result):
        self._sync_busy = False
        self.render()

    def _sync_error(self, error):
        self._sync_busy = False
        self.render()
        self.status.setText(self.status.text() + '  |  Sync failed: ' + error.splitlines()[0])

    def import_holidays(self):
        year, ok = QInputDialog.getInt(self, 'NSE holidays', 'Year:', today().year, 2020, 2100)
        if not ok:
            return
        dates, ok = QInputDialog.getMultiLineText(self, 'NSE holidays',
            'Paste the complete official NSE equity-market holiday dates, one per line (YYYY-MM-DD).')
        if not ok:
            return
        try:
            count = research_holidays.import_dates(year, dates.splitlines())
        except ValueError as exc:
            QMessageBox.warning(self, 'Invalid holiday list', str(exc))
            return
        self._holiday_message = f'  |  Imported {count} holidays for {year}.'
        self.render()

    def refresh_holidays(self):
        if self._holiday_busy:
            return
        self._holiday_busy = True
        def fetch(_progress):
            try:
                return research_holidays.refresh(), None
            except Exception:
                return None, 'NSE holiday update unavailable; cached calendar retained. Use NSE holidays to import the official list.'
        run_task(fetch, on_done=self._holiday_done)

    def _holiday_done(self, result):
        self._holiday_busy = False
        years, error = result
        self._holiday_message = '  |  ' + error if error else ''
        self.render()
