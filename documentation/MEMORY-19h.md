# Phase 19h memory benchmark

Linux ru_maxrss, fresh subprocess per operation; synthetic 4000x3000 RGBA images. Baseline is peak after first image, not current RSS. Collage models retain originals and 960x720 resized images, excluding Tk and other application state. Results are illustrative, not live GUI measurements.

```
Operation          Base MiB   Peak MiB  Extra MiB
background-old        139.4      231.4       92.0
background-new        139.4      185.5       46.1
thumbnail-old         139.4      239.3       99.9
thumbnail-new         139.4      193.4       54.0
resize                139.4      218.0       78.6
collage-4             139.4      344.5      205.1
collage-5             139.4      392.9      253.5
```
