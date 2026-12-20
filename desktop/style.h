#pragma once
const char *styles = R"QSS(
QWidget { color:#172f39; font-size:14px; }
QMainWindow, QDialog, QWidget#paper, QWidget#home {background:#f6f9fa;}
QLabel {background:transparent;}
QLabel#title {font-size:26px;font-weight:bold;color:#132e35;}
QLabel#section {font-size:17px;font-weight:bold;}
QLabel#muted {font-size:13px;color:#667e89;}
QLabel#caption {font-size:12px;color:#6b808a;}
QFrame#rail {background:#102830;}
QFrame#rail QLabel {color:#eefafa;}
QFrame#rail QLabel#quiet {font-size:12px;color:#91acb3;}
QFrame#rail QLabel#word {font-family:"DejaVu Sans";font-size:19px;color:white;font-weight:bold;}
QFrame#rail QLabel#version {font-size:11px;color:#9eb7bc;}
QFrame#rail QFrame#rule {background:#29424a;}
QPushButton, QComboBox {border:1px solid #d5e0e3;padding:6px 12px;border-radius:9px;background:#ffffff;}
QPushButton:hover, QComboBox:hover {background:#eef8f7;border-color:#96ccc6;}
QPushButton:pressed {background:#d6eeeb;}
QPushButton:disabled, QComboBox:disabled {color:#859ba2;background:#edf3f4;}
QPushButton:focus, QComboBox:focus, QLineEdit:focus {border:1px solid #2aa497;}
QFrame#rail QPushButton {background:transparent;text-align:left;color:#cfe0e3;padding:6px 11px;border:1px solid transparent;}
QFrame#rail QPushButton:hover {background:#203d46;color:white;}
QFrame#rail QPushButton:disabled {color:#738c95;}
QFrame#rail QPushButton#new {background:#104c4c;color:#b9fae8;border:1px solid #22665f;text-align:center;font-weight:bold;}
QFrame#rail QPushButton#new:hover {background:#1b625f;}
QFrame#rail QPushButton#project {background:#1c3640;border:1px solid #31515b;color:#f4fbfc;}
QFrame#rail QPushButton#project:hover {border-color:#39bca8;}
QFrame#rail QPushButton#add {padding:0px;text-align:center;background:#28444d;}
QFrame#rail QPushButton#add:hover {background:#35616b;}
QFrame#rail QListWidget {background:transparent;border:0;color:#d7e9eb;outline:none;font-size:12px;}
QFrame#rail QListWidget::item {border-radius:5px;padding:4px;}
QFrame#rail QListWidget::item:selected, QFrame#rail QListWidget::item:hover {background:#25444c;color:white;}
QFrame#rail QListWidget::indicator {width:12px;height:12px;border:1px solid #6b9099;background:#152f37;border-radius:4px;}
QFrame#rail QListWidget::indicator:checked {background:#51dbc2;border-color:#94e9d8;}
QFrame#bar {background:white;border-bottom:1px solid #e4ecee;}
QFrame#composer {background:#fff;border:1px solid #cadde0;border-radius:18px;}
QFrame#tools, QFrame#card {background:white;border:1px solid #dce7e9;border-radius:14px;}
QFrame#card:hover {border-color:#78c7bd;background:#fafffe;}
QFrame#card QLabel#cardTitle {font-size:14px;color:#153a41;font-weight:bold;}
QFrame#card QLabel#cardSub {font-size:12px;color:#688089;}
QPushButton#primary {background:#087e76;color:#fff;border:none;padding:6px 16px;font-weight:bold;}
QPushButton#primary:hover {background:#006c64;}
QPushButton#primary:disabled {background:#88b9b6;}
QPushButton#send {background:#087e76;border-radius:13px;border:none;padding:0px;}
QPushButton#send:hover {background:#00695f;}
QPushButton#send:disabled {background:#6ca29e;}
QPushButton#mode {background:#f2f6f7;color:#49636c;font-size:13px;padding:3px 11px;border:1px solid transparent;}
QPushButton#mode:checked {background:#d9f5ee;color:#006e65;border:1px solid #9de0cf;font-weight:bold;}
QPushButton#plain {padding:3px 8px;background:transparent;color:#4f6972;border:1px solid transparent;}
QPushButton#plain:hover {background:#edf5f5;}
QLineEdit, QPlainTextEdit, QTextBrowser {border:1px solid #d4e4e6;background:white;padding:8px;border-radius:10px;selection-background-color:#157e77;}
QFrame#rail QLineEdit {color:#eefafa;background:#1c3640;border:1px solid #31515b;border-radius:7px;padding:2px 8px;font-size:12px;}
QFrame#rail QLineEdit:focus {border-color:#39bca8;}
QPlainTextEdit#prompt {border:none;background:transparent;font-size:15px;padding:0px;}
QPlainTextEdit#stream {border:none;background:transparent;padding:0px;font-size:15px;}
QComboBox {font-size:13px;padding:4px 10px;}
QComboBox::drop-down {width:23px;border:none;}
QComboBox QAbstractItemView {background:white;color:#16343c;selection-background-color:#dbf5ee;selection-color:#006c61;padding:5px;}
QCheckBox {spacing:7px;color:#44616b;font-size:13px;}
QScrollBar:vertical {background:transparent;width:8px;}
QScrollBar::handle:vertical {border-radius:4px;background:#adc5c9;min-height:28px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QToolTip {color:white;background:#143740;border:none;padding:6px;}
)QSS";
