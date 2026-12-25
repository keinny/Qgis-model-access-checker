# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Processing provider that holds the access check."""

import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algorithm import CheckAccessAlgorithm


class AccessCheckerProvider(QgsProcessingProvider):
    def loadAlgorithms(self):  # noqa: N802 (QGIS API name)
        self.addAlgorithm(CheckAccessAlgorithm())

    def id(self):
        return "accesschecker"

    def name(self):
        return "Access Checker"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
