"""Writing files without following a link and without touching an input.

Every script in this folder writes through here. The rule (CWE-59, SEI CERT POS01-C):
do not check a path and then open it; write a new file beside the destination
(exclusive create, random name) and move it into place with os.replace. A rename
never follows a symbolic link at the destination: a link planted there is replaced
by the new file and the file it pointed at is left alone. This needs no O_NOFOLLOW,
so it behaves the same on Windows.

Refused outright: a destination that is the same file as an input (same path, a hard
link, or reached through a linked folder), a destination that is a directory, and a
destination outside the folder the caller named.
"""
import os
import sys
import tempfile

sys.dont_write_bytecode = True


class WriteRefused(Exception):
    pass


def real(path):
    return os.path.realpath(os.path.abspath(path))


def same_file(a, b):
    """True if a and b are one file on disk (by resolved path or by inode)."""
    if real(a) == real(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def inside(path, folder):
    """True if path, after resolving its folder's links, lies inside folder."""
    folder = real(folder)
    parent = real(os.path.dirname(os.path.abspath(path)))
    try:
        return os.path.commonpath([parent, folder]) == folder
    except ValueError:          # different drives on Windows
        return False


def check_target(path, inputs=(), within=None, force=False):
    """Raise WriteRefused unless `path` may be written. Returns the absolute path."""
    path = os.path.abspath(path)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise WriteRefused("folder %s does not exist" % folder)
    if within is not None and not inside(path, within):
        raise WriteRefused("refusing to write outside %s" % real(within))
    if os.path.isdir(path) and not os.path.islink(path):
        raise WriteRefused("%s is a folder" % path)
    for src in inputs:
        if src and os.path.lexists(src) and (same_file(path, src) if os.path.exists(path) else real(path) == real(src)):
            raise WriteRefused("%s is the input %s (or a link to it); the original is never overwritten"
                               % (path, os.path.basename(src)))
    if os.path.lexists(path) and not force:
        raise WriteRefused("%s exists; pass --force to replace it" % path)
    return path


def _temp_beside(path):
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=os.path.splitext(path)[1], dir=os.path.dirname(path))
    return fd, tmp


def write_bytes(path, data, inputs=(), within=None, force=True):
    """Write data to path: new file beside it, then os.replace. Never follows a link at path."""
    path = check_target(path, inputs, within, force)
    fd, tmp = _temp_beside(path)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        mask = os.umask(0)          # mkstemp makes the file private; give it the usual rights of a new file
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def write_text(path, text, inputs=(), within=None, force=True, newline=None):
    data = text if newline is None else text.replace("\r\n", "\n").replace("\n", newline)
    return write_bytes(path, data.encode("utf-8"), inputs, within, force)


def place(src, path, inputs=(), within=None, force=True):
    """Put the finished file `src` (from a private temp folder) at `path` the same way."""
    with open(src, "rb") as fh:
        data = fh.read()
    return write_bytes(path, data, inputs, within, force)


def scratch_dir(prefix):
    """A private temp folder (mode 700) for a tool that insists on writing a file itself."""
    return tempfile.mkdtemp(prefix=prefix)
