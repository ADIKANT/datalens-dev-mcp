## Summary

Describe the problem and the smallest change that solves it.

## Validation

Follow the [behavior checks](../docs/testing/behavior-checks.md). Use synthetic inputs only.

- What failed before the change? What independent result did you expect and what did you observe?
- Which boundary, failure or preservation case did you exercise?
- Which commands ran? Include relevant interaction or performance evidence and any unverified scope.

Run final offline acceptance when the change is ready.

```text
python -m pytest tests/replacement -q --verify-domain-coverage --durations=10
```

## Safety and provenance checklist

- [ ] Tests cover changed behavior.
- [ ] User-visible changes are documented.
- [ ] Route-policy changes include matching config, schema, validator, example, documentation, and test updates.
- [ ] The change preserves explicit read-only scope and guarded-write semantics.
- [ ] Fixtures and examples are synthetic.
- [ ] The diff contains no credentials, private IDs, customer data, raw exports, absolute home paths, books, courses, copied chapters, or full documentation mirrors.
- [ ] Any permitted third-party adaptation includes source, copyright, license, attribution, and modification details.
