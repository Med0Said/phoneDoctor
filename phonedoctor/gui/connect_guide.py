"""'Connect your phone' page shown until an authorised device is present."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

GUIDE_HTML = """
<h3>1. Turn on Developer options</h3>
<p>Open <b>Settings &gt; About phone</b> and tap <b>Build number</b> 7 times.
On some brands it is in a sub-menu:</p>
<ul>
<li><b>OPPO / realme / OnePlus (ColorOS):</b> Settings &gt; About device &gt; Version &gt; Build number</li>
<li><b>Samsung:</b> Settings &gt; About phone &gt; Software information &gt; Build number</li>
<li><b>Xiaomi / Redmi / POCO:</b> Settings &gt; About phone &gt; OS version (MIUI / HyperOS version)</li>
<li><b>Pixel and most others:</b> Settings &gt; About phone &gt; Build number</li>
</ul>
<h3>2. Turn on USB debugging</h3>
<p>Open <b>Developer options</b> and switch on <b>USB debugging</b>.<br>
OPPO / realme: Settings &gt; Additional settings (System settings) &gt; Developer options.</p>
<h3>3. Connect and allow</h3>
<p>Connect the phone with a data-capable USB cable. On the phone, a prompt
<i>“Allow USB debugging?”</i> appears: tick <b>Always allow from this computer</b> and tap <b>Allow</b>.
If no prompt appears, unlock the phone, pull down the notification shade and set the USB mode to
<b>File transfer</b>, then unplug and replug.</p>
<h3>Still not detected?</h3>
<ul>
<li><b>Windows:</b> some brands need their USB driver (e.g. OPPO/realme, Samsung). Install it from the
manufacturer's site, or Google's USB driver for Pixel phones.</li>
<li><b>Linux:</b> add a udev rule for your phone if the status says “no permissions”.</li>
<li>Try another cable or port: many cheap cables only carry power.</li>
<li>In Developer options, tap <b>Revoke USB debugging authorizations</b>, then reconnect.</li>
</ul>
<p style="color:#6c6f73">PhoneDoctor only reads information from your phone. It never changes settings,
deletes data or installs apps.</p>
"""


class ConnectGuide(QWidget):
    retry = Signal()
    open_scan = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 24, 32, 24)
        eyebrow = QLabel("SETUP")
        eyebrow.setObjectName("eyebrow")
        title = QLabel("Connect your phone")
        title.setObjectName("h1")
        self.status = QLabel("Looking for devices…")
        self.status.setObjectName("h2")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        guide = QTextBrowser()
        guide.document().setDefaultStyleSheet("h3 { font-size: 14px; margin-top: 14px; } li { margin: 2px 0; }")
        guide.setOpenExternalLinks(False)
        guide.setHtml(GUIDE_HTML)
        btns = QHBoxLayout()
        retry = QPushButton("Check again")
        retry.setObjectName("primary")
        retry.clicked.connect(self.retry)
        open_btn = QPushButton("Open a saved scan…")
        open_btn.clicked.connect(self.open_scan)
        btns.addWidget(retry)
        btns.addWidget(open_btn)
        btns.addStretch(1)
        lay.addWidget(eyebrow)
        lay.addWidget(title)
        lay.addWidget(self.status)
        lay.addWidget(guide, 1)
        lay.addLayout(btns)

    def set_status(self, text: str, color: str = "#1b1d1f") -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {color};")
