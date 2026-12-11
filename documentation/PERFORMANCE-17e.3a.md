# Phase 17e.3a — Web PNG and MMS JPEG export investigation

Benchmark-only increment. No production changes. Source: accepted Phase 17e.1b `pictureframe/image_processing.py` (SHA-256 31d803a14507cf1a7c68f4a1e5933386a42bcd0a91eab0210091568ac5149213). The display exports PNG via `save_web_picture` then publishes it using an atomic replace; ordinary MMS uses `save_mms_picture`. The separate collage PostScript/EPS path and network uploads are excluded.

## Method

Run `python3 -m benchmarks.benchmark_exports --rounds 5` from the project root. Synthetic deterministic smooth RGB texture (bicubic upsampling of a seeded 256-pixel tile), fully opaque RGBA, mixed-alpha RGBA, and RGB controls. Use `--texture noise` for an uncorrelated texture, `--size WIDTH HEIGHT` to vary orientation and dimensions, `--full-web` to include unscaled PNG export. One warmup pass, alternating order, exact median wall-clock time of completed file writes into temporary files; no fsync, upload, web browser or network latency. Resize and encode stage times are measured separately, not summed. Source mode, dimensions, pixels and metadata are checked before/after. PNG candidates must decode to identical pixels, dimensions, mode and metadata; opaque-RGB candidate must also have identical encoded bytes. Faster compression changes bytes and may change size. Sampled process FD/thread counts must stay unchanged. Timing sample arrays are intentionally short; this is not a peak-memory or long-run leak benchmark.

Native RGBA bicubic resize uses premultiplied alpha; its Pillow resize call does not forward reducing_gap to the recursive resize. The experimental RGB resize therefore does not enable integer pre-reduction on the opaque path. Mixed-alpha images must keep native resizing. The PNG compression experiment sets compress_level=1 (default remains unchanged in production); the existing PNG quality=55 argument does not select the compression level. JPEG resize-before-convert is exploratory, not a candidate for acceptance if it changes pixels or bytes. Even opaque RGBA at larger downscale ratios can differ because the existing RGB thumbnail uses integer pre-reduction. Preserve convert-before-resize for MMS.

## Local results

Python 3.13.5 / Pillow 12.3.0 / x86_64, 3000x2000 smooth fixture, three measured rounds:

| Case | Current PNG ms | Opaque RGB ms | Fast PNG ms | Combined ms | Fast PNG size delta | Current MMS ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Opaque | 149.437 | 109.766 | 117.972 | 89.721 | +4.64% | 21.030 |
| Mixed | 141.379 | 146.188 | 134.310 | 119.610 | +6.03% | 19.943 |
| RGB | 45.466 | 46.149 | 45.642 | 44.949 | +0.54% | 14.639 |

Opaque resize-only: 78.332 vs 54.613 ms; PNG encode-only 58.063 vs 40.388 ms. Exact PNG equality checks passed. MMS reorder changed bytes and decoded pixels for opaque and mixed RGBA at 6 MP. Existing image-processing tests passed (32). Additional smoke cases: 1201x801 noisy with full web export (two rounds), 801x1201, 600x400, 1x1300 and 1300x1 (one round each). All PNG checks passed. No actual private photos, real display, network, or MMS messages were used. No peak RSS or target ARM measurement yet.

## Decision gate

Benchmark on clevo with Pillow 12.1.1, then consider byte-identical opaque web resize. Do not adopt fast compression without considering output size, web transport, and memory. Keep MMS semantics. Separate potential collage EPS directory inconsistency (`MMS_DIR` write vs `WEB_DIR` read) from performance work; investigate only with configuration/tests, not changed here. Keep production and existing coverage unchanged in this increment.
