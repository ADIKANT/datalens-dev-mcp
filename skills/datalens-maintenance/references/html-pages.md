# Standalone HTML Page boundary

Selectively adapted and capability-gated from upstream DataLens skills. Copyright 2026 YANDEX LLC, Apache-2.0. [Pinned sources and modifications](../../datalens-inspect/references/upstream-provenance.md).

First identify the consumer from current object type and the request. A standalone HTML Page is a report rendered by the platform in a sandboxed iframe. HTML inside an Editor table/chart is governed by [Editor authoring](../../datalens-editor/references/editor-authoring.md), including its supported `Editor.generateHtml` usage. The shared word HTML does not make their runtimes interchangeable.

## Capability before delivery

For a [Cloud HTML page](https://yandex.cloud/ru/docs/datalens/html-pages/) check internal links such as `href="#detail"` against a unique element with `id="detail"`. Open the target in normal view and full screen. Confirm that the heading remains visible after navigation and after pressing Escape. Use the page's shared link for delivery. Keep the temporary preview URL private.

Use `dl_html_page_preview` for a requested temporary preview with a selected revision, theme and language. SDK 3.4.0 metadata selects object identity and saved/published/exact revision. The read owner obtains an official preview URL for that exact revision and immediately reads bounded UTF-8 HTML with a separate credential-free client. Keep temporary signed URLs out of Git and durable logs. Preview failure leaves content unverified; it does not prove that metadata or a write failed.

Create/update uses the existing typed write owner and semantic content readback. Keep the authored UTF-8 file as an editable artifact. The exact verified policy v3 prefix (CSP, charset, sizing style and host-height script) is normalized by its full digest; marker comments alone never authorize skipping content. Unknown or changed prefixes remain mismatches. Separately added CSP is normalized only when absent from authored content. Existing-revision publish needs a fresh `publishedId` matching the selected saved revision and target identity; report content status separately. No generic invoke or browser write fallback is needed.

Use explicit saved/published selection; preview defaults must not choose the branch implicitly. Local artifact, content-checked revision, publication and platform render are distinct evidence. Verify theme/lang and the requested interaction in Browser for visible Page changes.

## Linked datasets

Check the active `createHtmlPage` or `updateHtmlPage` schema for `allowedEntryIds` and `getHtmlPage` for `includeLinks`. Resolve each dataset on the target installation. A page link alone establishes neither viewer permissions nor row access. Keep the sandbox protections.

- On create, pass `allowed_entry_ids` on the HTML Page draft. Use at most five distinct, verified dataset IDs. Check the links on the saved revision.
- Before editing, read the full saved Page with its links. Review `patch.allowedEntryIds` as a complete replacement with `expected_revision`. Omit it for an unrelated text edit. An explicit empty array revokes all linked dataset access. Unknown current links are a reason to stop that change.
- Publish the verified saved revision separately. Compare dataset IDs independent of order and check the content on the requested branch. A repeated, missing or substituted ID fails verification. Exercise the intended viewer role and the empty response when data access matters.

## Author against the confirmed Page contract

Cloud supports [links to anchors in the same Page](https://yandex.cloud/ru/docs/datalens/html-pages/). Use matching local fragment IDs and test them in the framed preview. Keep navigation to a different site on the supported host protocol.

The pinned upstream Page reference describes an opaque-origin iframe with `sandbox=allow-scripts` and injected CSP. It permits approved static resources while blocking data-network calls. Verify applicability to the target installation before relying on these details:

- Deliver raw UTF-8 HTML with an early charset declaration, no enclosing Markdown fences. Inline only data approved for this artifact. Avoid sensitive viewer data, secrets or runtime parameters in an exported static report.
- Keep interaction state in memory. Fetch/XHR/WebSocket, persistent storage, workers, nested frames, form submissions and ordinary browser downloads are unavailable in this Page contract.
- The upstream allowlist includes jsDelivr, cdnjs, Tailwind CDN and yastatic for scripts; styles also permit Google Fonts CSS. Fonts allow jsDelivr/cdnjs/Google font files and `data:`; images allow yastatic, `data:` and `blob:`; media use `data:` or `blob:`. A different deployment's verified policy takes precedence.
- Read supported `theme` and `lang` query parameters, with sensible defaults. For the confirmed host protocol, exports use `EXPORT` with `data={name,mime,data}`; external links use `OPEN_URL` with `data={url}`. Send host messages only in the framed runtime; preserve ordinary local-preview navigation when no parent handles them.
- Respect the active adapter/provider size limit. The upstream 5–10 MB guidance is not permission to exceed a stricter local limit. Serving URLs can be short-lived; do not treat one as a durable published identity.

Local file preview checks encoding, content and interaction. Platform iframe verification additionally checks actual CSP, resources, theme/language, host export/link behavior and visible output. Lint, local preview and platform render are separate evidence. An unavailable Browser check remains unverified; a blank rendered page is an unresolved defect even when metadata and revision readbacks are correct.
