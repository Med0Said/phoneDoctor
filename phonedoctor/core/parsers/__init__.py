"""Pure text parsers: raw command output -> Python data. No ADB, no Qt.

Every parser must tolerate empty input, vendor-specific extra lines and
missing fields, returning empty/None rather than raising.
"""
