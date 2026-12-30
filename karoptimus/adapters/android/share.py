"""Hands a file to the person: into Downloads/KarOptimus, and then to the app that they choose in Android's own sheet.

Android 10 and later let an app put its own file there without any permission, and answer with an address that other
apps may read. Nothing is sent from here. If the person closes the sheet, the file simply lies in their downloads.
"""

import contextlib

from karoptimus.adapters.android import api

SINCE = 29                      # Android 10. Before that a file needs a permission, so the caller asks for a place
FOLDER, KIND = "Download/KarOptimus", "application/zip"


def _write(java: api.Java, address: object, data: bytes) -> None:
    stream = java.context.getContentResolver().openOutputStream(address)
    try:
        stream.write(data)
        stream.flush()
    finally:
        stream.close()


def _choose(java: api.Java, address: object, name: str, title: str) -> None:
    """Android's own list of apps. Only the chosen one may read the file, and only this file. The list itself may read
    the file's name through the clip. Without it the list shows a bare number there."""
    def words(text: str) -> object:
        return java.cast("java.lang.CharSequence", java.find("java.lang.String")(text))
    intent = java.find("android.content.Intent")
    wanted = intent(intent.ACTION_SEND)
    wanted.setType(KIND)
    wanted.putExtra(intent.EXTRA_STREAM, java.cast("android.os.Parcelable", address))
    wanted.setClipData(java.find("android.content.ClipData").newRawUri(words(name), address))
    wanted.addFlags(intent.FLAG_GRANT_READ_URI_PERMISSION)
    java.activity.startActivity(intent.createChooser(wanted, words(title)))


def _share(java: api.Java, name: str, data: bytes, title: str) -> bool:
    if java.sdk < SINCE:
        return False
    store, values = java.context.getContentResolver(), java.find("android.content.ContentValues")()
    for key, value in (("_display_name", name), ("mime_type", KIND), ("relative_path", FOLDER)):
        values.put(key, value)
    address = store.insert(java.find("android.provider.MediaStore$Downloads").EXTERNAL_CONTENT_URI, values)
    if address is None:
        return False
    try:
        _write(java, address, data)
        _choose(java, address, name, title)
    except Exception:           # Java's errors have no common class of ours. Half a file helps nobody
        with contextlib.suppress(Exception):
            store.delete(address, None, None)
        raise
    return True


def share(name: str, data: bytes, title: str) -> bool:
    """False if this phone can't, and then nothing is left behind."""
    try:
        return bool(api.ask(lambda java: _share(java, name, data, title)))
    except Exception:
        return False
