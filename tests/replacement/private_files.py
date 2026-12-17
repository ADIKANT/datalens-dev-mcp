"""Independent checks for private test fixtures on POSIX and Windows."""
from __future__ import annotations

import os


def permissions(path, mode):
    if os.name != "nt":
        path.chmod(mode)
        return
    import win32security as security

    sid = user_sid()
    # Block file creation during a simulated storage failure, retaining the
    # fixture owner's rights to restore the owner and ACL after the fault.
    rights = "FA" if mode & 0o200 else "FRFXWDWO"
    # SetNamedSecurityInfo also replaces inherited entries on existing children.
    # Only the directory loses create-file permission. Existing lock files must
    # remain writable while the test blocks receipt replacement and restores it.
    children = f"(A;OICIIO;FA;;;{sid})" if path.is_dir() else ""
    extra = "(A;;FR;;;WD)" if mode & 0o077 else ""
    descriptor = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;;{rights};;;{sid}){children}{extra}", security.SDDL_REVISION_1
    )
    security.SetNamedSecurityInfo(
        str(path), security.SE_FILE_OBJECT,
        security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION
        | security.PROTECTED_DACL_SECURITY_INFORMATION,
        security.ConvertStringSidToSid(sid), None, descriptor.GetSecurityDescriptorDacl(), None,
    )


def user_sid():
    import win32api
    import win32con
    import win32security as security

    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    return security.ConvertSidToStringSid(security.GetTokenInformation(token, security.TokenUser)[0])


def assert_private(path):
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
        return
    import win32security as security

    descriptor = security.GetNamedSecurityInfo(
        str(path), security.SE_FILE_OBJECT, security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION
    )
    owner = user_sid()
    assert security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner()) == owner
    acl = descriptor.GetSecurityDescriptorDacl()
    assert acl is not None and acl.GetAceCount() == 1
    header, _, trustee = acl.GetAce(0)
    assert header[0] == security.ACCESS_ALLOWED_ACE_TYPE
    assert security.ConvertSidToStringSid(trustee) == owner


def link(alias, target):
    if os.name != "nt":
        alias.symlink_to(target)
    elif target.is_dir():
        import _winapi

        _winapi.CreateJunction(str(target), str(alias))
    else:
        alias.hardlink_to(target)
