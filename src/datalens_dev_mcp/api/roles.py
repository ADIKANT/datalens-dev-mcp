"""Reviewed Cloud and Enterprise role families. Provider scopes and tenant roles are separate."""

BINDINGS = {
    "workbook": ("workbookId", "listWorkbookAccessBindings", "updateWorkbookAccessBindings"),
    "collection": ("collectionId", "listCollectionAccessBindings", "updateCollectionAccessBindings"),
    "shared_entry": ("entryId", "listSharedEntryAccessBindings", "updateSharedEntryAccessBindings"),
}
ROLE_FAMILY = {"workbook": "workbooks", "collection": "collections", "shared_entry": "sharedEntries"}
ROLE_NAMES = {
    "workbook": ("limitedViewer", "viewer", "editor", "admin"),
    "collection": (
        "visitor",
        "limitedViewer",
        "viewer",
        "limitedEntryBindingCreator",
        "entryBindingCreator",
        "creator",
        "editor",
        "admin",
    ),
    "shared_entry": ("limitedViewer", "viewer", "limitedEntryBindingCreator", "entryBindingCreator", "editor", "admin"),
}
FOLDER_ROLES = ("acl_view", "acl_edit", "acl_adm", "acl_execute")
ROLES = {
    kind: tuple("datalens." + ROLE_FAMILY[kind] + "." + role for role in roles) for kind, roles in ROLE_NAMES.items()
}
ROLES["folder_entry"] = FOLDER_ROLES
ROLE_IMPACT = {
    "visitor": "Discover the collection and its location",
    "limitedViewer": "View visible content within the role's restrictions",
    "viewer": "View the object and available content",
    "limitedEntryBindingCreator": "Use permitted shared entries in bindings with restricted access",
    "entryBindingCreator": "Use shared entries in bindings with dependent content",
    "creator": "Create content in the collection",
    "editor": "Edit content and change dependent results",
    "admin": "Manage access, content and deletion",
    "acl_view": "View the entry",
    "acl_edit": "Edit the entry",
    "acl_adm": "Manage entry permissions",
    "acl_execute": "Use the entry for execution",
}
SUBJECT_TYPES = {
    "USER_ACCOUNT": "userAccount",
    "SERVICE_ACCOUNT": "serviceAccount",
    "GROUP": "group",
    "INVITEE": "invitee",
    "_system": "system",
}
