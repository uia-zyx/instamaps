# Synthetic codec experiment (not a production benchmark)

Pillow 13.0.0, libjpeg-turbo, WebP, AVIF; FFmpeg 7.1.6 libx264/libvpx/libaom. Shared host under other workloads, 2 encoding threads for video. JPEG quality89 used in all sizes for codec comparison; actual previews use84 and thumbnails80. Three generated images and three dimensions, no user media. Three measured encodes after one warm-up; reported median. RGB PSNR vs uncompressed synthetic reference; non-identical codec quality levels, not perceptual equivalence. Video: 720p30, 2sec synthetic testsrc2, no audio, FFV1 lossless source, three encodes, SSIM. All codecs decoded natively. Chromium capability probe unavailable because the local browser network-service sandbox failed; no universal client compatibility claim. Existing MIME/URL contract supports only JPEG/MP4 derivatives.

## Images

| Fixture | px | Codec | Bytes | Encode ms | Decode ms | PSNR dB |
|---|---:|---|---:|---:|---:|---:|
| landscape | 2048 | jpeg-baseline | 380434 | 26.45 | 18.9 | 38.91 |
| landscape | 2048 | jpeg-progressive | 361448 | 88.17 | 48.57 | 38.91 |
| landscape | 2048 | webp-q89 | 383216 | 401.88 | 103.21 | 41.57 |
| landscape | 2048 | avif-q75 | 280344 | 3703.45 | 137.47 | 39.84 |
| landscape | 1280 | jpeg-baseline | 105081 | 14.52 | 11.21 | 42.1 |
| landscape | 1280 | jpeg-progressive | 100469 | 46.91 | 21.06 | 42.1 |
| landscape | 1280 | webp-q89 | 67930 | 331.41 | 32.21 | 41.95 |
| landscape | 1280 | avif-q75 | 57152 | 1519.56 | 34.21 | 41.59 |
| landscape | 400 | jpeg-baseline | 10785 | 0.85 | 1.04 | 42.55 |
| landscape | 400 | jpeg-progressive | 10585 | 4.74 | 1.48 | 42.55 |
| landscape | 400 | webp-q89 | 5462 | 28.08 | 3.93 | 42.58 |
| landscape | 400 | avif-q75 | 3739 | 48.35 | 34.57 | 42.78 |
| texture | 2048 | jpeg-baseline | 1104972 | 117.23 | 93.56 | 35.38 |
| texture | 2048 | jpeg-progressive | 1044094 | 211.19 | 66.18 | 35.38 |
| texture | 2048 | webp-q89 | 1119036 | 844.12 | 125.23 | 40.76 |
| texture | 2048 | avif-q75 | 907685 | 2736.39 | 81.84 | 37.59 |
| texture | 1280 | jpeg-baseline | 321176 | 34.63 | 16.07 | 36.07 |
| texture | 1280 | jpeg-progressive | 302803 | 41.33 | 26.37 | 36.07 |
| texture | 1280 | webp-q89 | 324638 | 213.45 | 33.66 | 40.8 |
| texture | 1280 | avif-q75 | 258035 | 1363.48 | 99.59 | 38.54 |
| texture | 400 | jpeg-baseline | 18278 | 0.8 | 3.56 | 41.33 |
| texture | 400 | jpeg-progressive | 17150 | 6.95 | 1.88 | 41.33 |
| texture | 400 | webp-q89 | 13990 | 17.76 | 5.86 | 40.83 |
| texture | 400 | avif-q75 | 8685 | 140.43 | 8.75 | 40.73 |
| graphic | 2048 | jpeg-baseline | 133840 | 11.71 | 20.71 | 39.42 |
| graphic | 2048 | jpeg-progressive | 130508 | 51.23 | 33.01 | 39.42 |
| graphic | 2048 | webp-q89 | 44268 | 258.1 | 40.85 | 39.34 |
| graphic | 2048 | avif-q75 | 21634 | 2026.18 | 30.7 | 39.54 |
| graphic | 1280 | jpeg-baseline | 89408 | 6.06 | 5.82 | 38.0 |
| graphic | 1280 | jpeg-progressive | 89870 | 13.65 | 19.65 | 38.0 |
| graphic | 1280 | webp-q89 | 28516 | 110.44 | 10.66 | 38.11 |
| graphic | 1280 | avif-q75 | 18830 | 649.66 | 17.86 | 38.21 |
| graphic | 400 | jpeg-baseline | 18478 | 0.63 | 0.61 | 33.62 |
| graphic | 400 | jpeg-progressive | 18642 | 1.58 | 1.29 | 33.62 |
| graphic | 400 | webp-q89 | 7942 | 21.21 | 3.33 | 33.83 |
| graphic | 400 | avif-q75 | 5716 | 39.95 | 5.88 | 33.8 |

## Video

| Codec | Bytes | Median encode ms | Single decode ms | SSIM |
|---|---:|---:|---:|---:|
| h264-veryfast | 677058 | 2314.44 | 715.26 | 0.978382 |
| h264-fast | 762816 | 2813.77 | 431.65 | 0.979073 |
| h264-medium | 758580 | 2270.05 | 808.53 | 0.97914 |
| vp9 | 857230 | 4479.92 | 334.55 | 0.996531 |
| av1 | 655473 | 10654.14 | 613.33 | 0.979762 |

## Decision

- Progressive JPEG: median 4% smaller, range 6% smaller to 1% bigger; median encode time 3.23x, same PSNR. No change.
- WebP: median 35% smaller but 22x encode, variation by texture. No change to public contract.
- AVIF: median 52% smaller but 105x encode. Potential optional derivatives only after workload/capability negotiation tests; not an upload default.
- AV1: 3.2% smaller at similar SSIM on the single test, 4.6x H.264 encode time. VP9 CRF32 has higher SSIM and larger size, not equal-quality comparison. Keep H264 veryfast MP4 faststart.
- No production changes. Further trials require representative opt-in media, matched visual quality, actual device support, concurrency and worker queue-budget measurements.
- Reproduce: python bench.py > results.jsonl.
