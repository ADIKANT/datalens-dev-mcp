"""Private local Windows files. Check security on the same handle used for I/O."""
from __future__ import annotations

import msvcrt
import os
import re
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pywintypes
import win32api
import win32con as con
import win32file
import win32security as security

_OPEN_LINK = 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
_READ_ATTRIBUTES = 0x0080
_ADD_FILE = 0x0002
_SECURITY = security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION


def _user() -> str:
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), con.TOKEN_QUERY)
    try:
        sid = security.GetTokenInformation(token, security.TokenUser)[0]
        return security.ConvertSidToStringSid(sid)
    finally:
        token.Close()


def _owner_only(user):
    attrs = pywintypes.SECURITY_ATTRIBUTES()
    attrs.bInheritHandle = False
    attrs.SECURITY_DESCRIPTOR = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"O:{user}D:P(A;;FA;;;{user})", security.SDDL_REVISION_1
    )
    return attrs


def _check_acl(handle, user):
    info = security.GetSecurityInfo(handle, security.SE_FILE_OBJECT, _SECURITY)
    acl = info.GetSecurityDescriptorDacl()
    if acl is None or security.ConvertSidToStringSid(info.GetSecurityDescriptorOwner()) != user:
        raise PermissionError("Private storage requires the current user as owner")
    # A normal profile may also grant SYSTEM and local Administrators.
    trusted = {user, "S-1-5-18", "S-1-5-32-544"}
    for index in range(acl.GetAceCount()):
        ace = acl.GetAce(index)
        if ace[0][0] == security.ACCESS_DENIED_ACE_TYPE:
            continue
        if (ace[0][0] != security.ACCESS_ALLOWED_ACE_TYPE
                or security.ConvertSidToStringSid(ace[2]) not in trusted):
            raise PermissionError("Shared or unrecognized private storage ACL")


def _check_type(handle, *, directory):
    if win32file.GetFileType(handle) != win32file.FILE_TYPE_DISK:
        raise PermissionError("Expected a disk file")
    info = win32file.GetFileInformationByHandle(handle)
    if (info[0] & con.FILE_ATTRIBUTE_REPARSE_POINT or bool(info[0] & con.FILE_ATTRIBUTE_DIRECTORY) != directory
            or (not directory and info[7] != 1)):
        raise PermissionError("Private storage cannot use links or special files")


@contextmanager
def directory_handles(path: Path, *, private=False):
    """Hold every ancestor without delete sharing until the child is open."""
    if (not path.is_absolute() or not re.fullmatch("[a-zA-Z]:", path.drive)
            or any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:])
            or (private and path == path.parent)):
        raise PermissionError("Expected an absolute local directory")
    with ExitStack() as stack:
        try:
            if win32file.GetDriveType(path.anchor) != win32file.DRIVE_FIXED:
                raise PermissionError("Private storage needs a local drive")
            for parent in [*reversed(path.parents), path]:
                if parent == parent.parent:
                    continue
                final = private and parent == path
                handle = win32file.CreateFile(
                    str(parent), _READ_ATTRIBUTES | (_ADD_FILE | con.READ_CONTROL if final else 0),
                    con.FILE_SHARE_READ | con.FILE_SHARE_WRITE, None, con.OPEN_EXISTING,
                    con.FILE_FLAG_BACKUP_SEMANTICS | _OPEN_LINK, None,
                )
                stack.callback(handle.Close)
                _check_type(handle, directory=True)
                if final:
                    _check_acl(handle, _user())
        except pywintypes.error:
            raise PermissionError("Cannot verify private storage directory") from None
        yield


def file_descriptor(path: Path, *, create: bool) -> int:
    if not path.name or ":" in path.name or path.name.endswith((" ", ".")):
        raise PermissionError("Expected an ordinary filename")
    with directory_handles(path.parent):
        try:
            user = _user()
            handle = win32file.CreateFile(
                str(path), con.READ_CONTROL | _READ_ATTRIBUTES | (con.GENERIC_WRITE if create else con.GENERIC_READ),
                0 if create else con.FILE_SHARE_READ, _owner_only(user) if create else None,
                con.CREATE_NEW if create else con.OPEN_EXISTING, _OPEN_LINK, None,
            )
            try:
                _check_type(handle, directory=False)
                _check_acl(handle, user)
                flags = os.O_BINARY | os.O_NOINHERIT | (os.O_WRONLY if create else os.O_RDONLY)
                fd = msvcrt.open_osfhandle(int(handle), flags)
            except BaseException:
                handle.Close()
                raise
            handle.Detach()  # The CRT now owns the checked handle.
            return fd
        except pywintypes.error as exc:
            if create and exc.winerror in (80, 183):
                raise FileExistsError("Private destination already exists") from None
            raise PermissionError("Cannot open private storage") from None
