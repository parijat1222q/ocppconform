# OCPP 1.6J message schemas

These 74 JSON files are the OCPP 1.6J message schemas the suite validates payloads against
without a network call or a schema-registry dependency: 56 vendored unmodified from the Open
Charge Alliance package, and 18 written for this suite from the security extension (below).

- Source: `OCPP_1.6_documentation.zip`, folder `OCPP_1.6_documentation/schemas/json/`,
  as republished unmodified by the `@ocpptools/schemas` package, version 0.1.0
  (<https://registry.npmjs.org/@ocpptools/schemas>), retrieved 2026-12-23. That package's
  `SOURCES.md` records the OCA download URL and the SHA-256 of the official package.
- 55 files carry the December 2019 stamp; `StopTransaction.json` carries April 2025 (the
  2025-04 errata). All are JSON Schema draft-04.
- Licence: CC BY-ND 4.0. The files are redistributed unmodified, with attribution, for
  validation only. They are not part of any published product.
- 1.6 names a schema after the action with no `Request` suffix: `Authorize.json` is the
  request payload and `AuthorizeResponse.json` the answer.

`ocppconform.schema.SchemaStore` validates against these with the same draft-04/06 subset
it uses for 2.0.1 and 2.1: `type`, `required`, `properties`, `additionalProperties`,
`items`, `minItems`, `maxItems`, `enum`, `minLength`, `maxLength`, `minimum`, `maximum`,
the combinators and local `$ref`.

## The security extension's messages are not in that package

The 56 vendored files are the base 1.6J document. The OCPP 1.6 security extension (the
whitepaper) defines messages the base document does not: CertificateSigned,
InstallCertificate, GetInstalledCertificateIds, DeleteCertificate, GetLog, LogStatusNotification,
SignedUpdateFirmware, SignedFirmwareStatusNotification and SecurityEventNotification, and their
responses. The package above carries no 1.6 schemas for them - its GetLog and
CertificateSigned files are the 2.0.1 ones - so eighteen files here are **not vendored**: they were
written for this suite from the whitepaper's message definitions, and their `id` says
`urn:ocppconform:1.6security:2020:12:` rather than the OCA's `urn:OCPP:` to make that plain.
They validate the payload shapes the cases that use those messages send and receive; they are not
a copy of any published file, and the base 56 are still byte-for-byte the package's. The four
Signed* schemas came later than the first twelve, for TC_080_CS and TC_081_CS, whose tables drive
SignedUpdateFirmware and SignedFirmwareStatusNotification rather than the base document's
UpdateFirmware and FirmwareStatusNotification. SecurityEventNotification and its response came
later again, for TC_077_CS and TC_078_CS, whose tables require the station to send the event; the
whitepaper gives the message three fields and this suite validates exactly those, without length
constraints, because a length this file guessed would fail a conformant station.

Those four are checked field by field against copies of the official security-extension schemas
(`urn:OCPP:Cp:1.6:2020:3:`) that third parties publish, read on 2026-12-29: the
`SignedFirmwareStatusNotification` page of ocpp-sim.dev and the `Signed*` files in danielgordon/ocpp
under `ocpp/v16/schemas/`. The field sets, the required lists and both status enums follow those
files; only the `$id` differs, so a schema here can never be mistaken for the OCA's own.
