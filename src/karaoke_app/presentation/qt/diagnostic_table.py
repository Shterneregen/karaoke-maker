"""Shared display for settings and installed component checks."""
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem


class DiagnosticTable(QTableWidget):
    def __init__(self):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels(["Component", "Status", "Details"])
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.setColumnWidth(0, 156)
        self.setColumnWidth(1, 120)
        self.setMinimumHeight(300)
        self.setStyleSheet("""
            QTableWidget {background:#191c28; gridline-color:#393949; selection-background-color:#513478}
            QTableWidget::item {padding:5px}
            QHeaderView::section {background:#292638; color:#dfd7ff; padding:6px; border:none}
        """)

    def populate(self, rows):
        self.setRowCount(len(rows))
        colors = {"OK": "#76e5b4", "Cached": "#76e5b4", "Optional": "#b9bfd2",
                  "Info": "#b9bfd2", "Not cached": "#ffd580", "Unavailable": "#ffd580"}
        for index, result in enumerate(rows):
            for column, value in enumerate((result.name, result.status, result.detail)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 1:
                    item.setForeground(QColor(colors.get(value, "#ff93a5")))
                self.setItem(index, column, item)
        self.resizeRowsToContents()
