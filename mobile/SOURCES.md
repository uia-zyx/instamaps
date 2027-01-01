# Native template provenance

- Official Capacitor CLI, core, Android and iOS 8.7.2, pinned by npm lockfile.
- Native Android and SwiftPM iOS templates extracted from the official
  CLI 8.7.2 npm distribution (SHA-256:
  `a41a64ed82445319f98a0dcfb942099a784c4ace41065c6947a66dda908e29a6`).
  Modified application IDs, app metadata, networking, visual resources,
  permissions, edge-to-edge handling, and build scripts.
- Gradle upstream wrapper JAR SHA-256:
  `7d3a4ac4de1c32b59bc6a4eb8ecb8e612ccd0cf1ae1e99f66902da64df296172`.
  Gradle binary distribution pinned to 8.14.8 by official checksum in
  wrapper properties. Reference: https://gradle.org/release-checksums/
- App icons and splash artwork are raster derivatives of
  `frontend/public/icon.svg`, not stock platform branding.
- Official Capacitor setup: https://capacitorjs.com/docs/v8/getting-started/environment-setup

## License notices

- `third_party_licenses/capacitor-MIT.txt` is the unmodified `package/LICENSE`
  extracted from the official Capacitor CLI 8.7.2 npm tarball listed above.
  The native starter templates are distributed in that package under this
  license.
- `third_party_licenses/gradle-Apache-2.0.txt` is the unmodified embedded
  `META-INF/LICENSE` extracted from the checked-upstream Gradle wrapper JAR.
  The wrapper scripts retain their original copyright and Apache-2.0 notices.
  The embedded JAR has no separate `META-INF/NOTICE` entry.
- Other dependencies retain their respective licenses; these files document
  the explicitly vendored native template and wrapper, not all transitives.
