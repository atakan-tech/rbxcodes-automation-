# Cloudflare Auto-Defense Log (rbxcodes.online)

Automated 10-minute Cloudflare Worker & WAF anomaly monitor.
- Thresholds: >=15,000 Worker req / 15m OR >=80,000 req/day (or projected >=80,000/day with >=3,000/15m).
- Auto-revert: after 60 minutes of calm traffic (<3,000 req / 15m).
- Verified bots (cf.client.bot), search engines, AdSense, and AI crawlers are NEVER challenged or blocked.

| Timestamp (UTC) | Worker 15m | Worker Today | Daily Proj | Action | Details |
|---|---:|---:|---:|---|---|
| 2026-12-21 15:19:16 UTC | 541 | 1,455,355 | 2,279,739 | noop | sec=None, shield=None | MISSING PERMS: Zone Settings:Read/Edit (HTTP 403), Zone WAF:Read/Edit (HTTP 403), Zone Analytics:Read (HTTP 200, errors=[{'message': "Actor 'com.cloudflare.api.token.ffe7501a01fc7222749e8e7ad057372b' does not have permission 'com.cloudflare.api.account.zone.analytics.read' for zone 72d3cbcc71219e378b16591defda5f42", 'path': None, 'extensions': {'code': 'authz', 'timestamp': '2026-12-21T15:19:18.311944331Z', 'ray_id': 'a6d7dd427e91c604-SEA'}}]) |
| 2026-12-21 15:59:31 UTC | 766 | 1,457,381 | 2,187,163 | noop | sec=None, shield=None | MISSING PERMS: Zone Settings:Read/Edit (HTTP 403), Zone WAF:Read/Edit (HTTP 403), Zone Analytics:Read (HTTP 200, errors=[{'message': "Actor 'com.cloudflare.api.token.ffe7501a01fc7222749e8e7ad057372b' does not have permission 'com.cloudflare.api.account.zone.analytics.read' for zone 72d3cbcc71219e378b16591defda5f42", 'path': None, 'extensions': {'code': 'authz', 'timestamp': '2026-12-21T15:59:32.830910505Z', 'ray_id': 'a6d81834e980eb69-SEA'}}]) |
| 2026-12-21 16:04:50 UTC | 857 | 1,457,785 | 2,175,697 | noop | sec=None, shield=None | MISSING PERMS: Zone Settings:Read/Edit (HTTP 403), Zone WAF:Read/Edit (HTTP 403) |
| 2026-12-21 16:13:20 UTC | 1,167 | 1,458,501 | 2,157,757 | noop | sec=medium, shield=False |
| 2026-12-21 17:10:40 UTC | 2,400 | 1,466,043 | 2,048,281 | noop | sec=medium, shield=False |
| 2026-12-21 17:46:01 UTC | 7,564 | 1,478,900 | 1,997,702 | mitigate_activated | Top countries: US:19032, MA:111, RU:78; expr_len=909 |
| 2026-12-21 17:54:56 UTC | 3,706 | 1,479,452 | 1,981,887 | dry_run_would_mitigate | Would set under_attack & enable shield (US:13744, RU:76, DE:24) |
| 2026-12-21 17:55:20 UTC | 3,526 | 1,479,453 | 1,981,141 | mitigate_activated | Top countries: US:13395, RU:76, DE:26; expr_len=956 |
| 2026-12-21 18:11:00 UTC | 57 | 1,479,515 | 1,952,769 | noop | sec=under_attack, shield=True |
| 2026-12-21 18:26:20 UTC | 35 | 1,479,556 | 1,925,766 | noop | sec=under_attack, shield=True |
| 2026-12-21 18:39:51 UTC | 5,504 | 1,485,057 | 1,909,608 | mitigate_activated | Top countries: DE:16776, US:5341, RU:88; expr_len=1204 |
| 2026-12-21 18:55:58 UTC | 2,815 | 1,488,180 | 1,886,458 | noop | sec=under_attack, shield=True |
| 2026-12-21 19:10:47 UTC | 8,996 | 1,497,197 | 1,873,472 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 19:25:58 UTC | 12,573 | 1,510,260 | 1,865,207 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 19:28:47 UTC | 13,243 | 1,513,092 | 1,864,201 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 19:41:13 UTC | 14,372 | 1,525,418 | 1,859,585 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 19:55:58 UTC | 15,479 | 1,541,182 | 1,855,637 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:10:58 UTC | 15,452 | 1,556,824 | 1,851,252 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:12:38 UTC | 14,475 | 1,557,845 | 1,849,921 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:26:01 UTC | 14,933 | 1,572,399 | 1,846,821 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:41:01 UTC | 15,340 | 1,588,002 | 1,842,601 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:56:00 UTC | 15,567 | 1,604,172 | 1,839,162 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 20:57:02 UTC | 15,630 | 1,605,106 | 1,838,733 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 21:11:02 UTC | 13,992 | 1,618,479 | 1,833,633 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 21:26:00 UTC | 14,694 | 1,633,701 | 1,829,331 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 21:38:04 UTC | 15,324 | 1,647,008 | 1,827,073 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 21:51:01 UTC | 14,596 | 1,659,640 | 1,822,912 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 22:05:59 UTC | 15,067 | 1,675,024 | 1,819,032 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 22:19:25 UTC | 14,848 | 1,688,592 | 1,815,391 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 22:35:59 UTC | 14,302 | 1,704,857 | 1,810,469 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 22:50:59 UTC | 15,466 | 1,720,603 | 1,807,206 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 22:58:10 UTC | 14,746 | 1,727,468 | 1,804,958 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 23:10:59 UTC | 14,645 | 1,740,257 | 1,801,573 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 23:25:57 UTC | 13,656 | 1,754,302 | 1,796,767 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 23:35:25 UTC | 12,615 | 1,762,824 | 1,793,433 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-21 23:51:00 UTC | 12,881 | 1,776,286 | 1,787,456 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 00:06:18 UTC | 14,604 | 5,143 | 1,175,395 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 00:11:36 UTC | 13,835 | 9,472 | 1,175,157 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 00:26:02 UTC | 14,982 | 24,374 | 1,348,034 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 00:41:00 UTC | 15,546 | 40,560 | 1,424,384 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 00:55:58 UTC | 16,553 | 57,623 | 1,482,201 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 01:11:02 UTC | 15,609 | 73,956 | 1,499,138 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 01:22:07 UTC | 16,791 | 87,018 | 1,525,764 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 01:36:01 UTC | 18,137 | 104,302 | 1,564,203 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 01:50:58 UTC | 17,390 | 122,298 | 1,586,872 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 02:05:58 UTC | 17,834 | 140,635 | 1,607,529 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 02:18:38 UTC | 17,988 | 156,258 | 1,623,052 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 02:30:59 UTC | 18,109 | 171,533 | 1,635,875 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 02:46:00 UTC | 17,744 | 189,670 | 1,645,292 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 03:01:00 UTC | 17,855 | 208,229 | 1,656,548 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 03:12:36 UTC | 17,742 | 222,317 | 1,662,042 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 03:26:00 UTC | 16,706 | 237,462 | 1,659,892 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 03:40:59 UTC | 15,962 | 254,057 | 1,655,501 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 03:55:58 UTC | 15,951 | 270,523 | 1,650,777 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 04:04:50 UTC | 16,351 | 280,734 | 1,651,119 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 04:20:59 UTC | 16,151 | 298,686 | 1,648,005 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 04:35:59 UTC | 16,062 | 315,134 | 1,644,178 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 04:50:59 UTC | 16,455 | 332,240 | 1,644,077 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 04:55:41 UTC | 15,951 | 337,222 | 1,642,226 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 05:10:59 UTC | 12,801 | 350,989 | 1,625,160 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2140 |
| 2026-12-22 05:26:00 UTC | 1,701 | 352,723 | 1,558,010 | noop | sec=medium, shield=True |
| 2026-12-22 05:41:00 UTC | 1,782 | 354,549 | 1,497,196 | noop | sec=medium, shield=True |
| 2026-12-22 05:55:58 UTC | 1,773 | 356,343 | 1,441,494 | noop | sec=medium, shield=True |
| 2026-12-22 06:10:59 UTC | 1,615 | 357,990 | 1,389,555 | noop | sec=medium, shield=True |
| 2026-12-22 06:25:59 UTC | 2,178 | 360,179 | 1,343,716 | reverted_to_baseline | Traffic calm >= 60m; reverted to baseline targeted shield |
| 2026-12-22 06:46:12 UTC | 1,961 | 362,813 | 1,286,175 | noop | sec=medium, shield=True |
| 2026-12-22 07:01:05 UTC | 2,468 | 365,313 | 1,249,235 | noop | sec=medium, shield=True |
| 2026-12-22 07:16:02 UTC | 1,743 | 367,079 | 1,212,233 | noop | sec=medium, shield=True |
| 2026-12-22 07:22:10 UTC | 1,826 | 367,906 | 1,198,136 | noop | sec=medium, shield=True |
| 2026-12-22 07:35:59 UTC | 1,594 | 369,370 | 1,166,441 | noop | sec=medium, shield=True |
| 2026-12-22 08:01:01 UTC | 3,856 | 374,732 | 1,121,807 | noop | sec=essentially_off, shield=True |
| 2026-12-22 08:16:13 UTC | 4,821 | 379,683 | 1,101,802 | noop | sec=essentially_off, shield=True |
| 2026-12-22 08:30:58 UTC | 5,284 | 385,108 | 1,085,277 | noop | sec=essentially_off, shield=True |
| 2026-12-22 08:39:30 UTC | 6,861 | 389,408 | 1,079,390 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 08:55:59 UTC | 5,800 | 396,217 | 1,064,481 | noop | sec=essentially_off, shield=True |
| 2026-12-22 09:11:00 UTC | 7,384 | 404,000 | 1,055,807 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 09:25:59 UTC | 5,055 | 409,252 | 1,041,210 | noop | sec=essentially_off, shield=True |
| 2026-12-22 09:46:00 UTC | 4,414 | 416,022 | 1,022,291 | noop | sec=essentially_off, shield=True |
| 2026-12-22 10:01:01 UTC | 4,749 | 420,973 | 1,008,622 | noop | sec=essentially_off, shield=True |
| 2026-12-22 10:16:01 UTC | 5,079 | 426,180 | 996,233 | noop | sec=essentially_off, shield=True |
| 2026-12-22 10:22:51 UTC | 6,467 | 429,819 | 993,704 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 10:36:18 UTC | 5,529 | 434,780 | 983,939 | noop | sec=essentially_off, shield=True |
| 2026-12-22 10:50:59 UTC | 6,669 | 441,519 | 976,646 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 11:05:59 UTC | 4,870 | 446,519 | 965,452 | noop | sec=essentially_off, shield=True |
| 2026-12-22 11:26:00 UTC | 6,419 | 454,726 | 954,509 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 11:41:04 UTC | 7,861 | 462,832 | 950,648 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 11:55:13 UTC | 7,686 | 470,187 | 946,642 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 12:10:58 UTC | 7,053 | 477,724 | 941,107 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 12:26:00 UTC | 7,563 | 485,757 | 937,641 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 12:40:57 UTC | 8,319 | 494,269 | 935,320 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 12:47:44 UTC | 8,938 | 498,720 | 935,415 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 13:01:03 UTC | 9,695 | 507,372 | 935,408 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 13:15:59 UTC | 8,329 | 516,213 | 933,865 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 13:30:58 UTC | 8,406 | 524,723 | 931,723 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 13:46:00 UTC | 9,252 | 534,508 | 931,816 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 13:46:28 UTC | 9,213 | 534,508 | 931,290 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 14:00:58 UTC | 10,635 | 545,448 | 933,963 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 14:16:01 UTC | 12,327 | 558,230 | 939,054 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 14:31:18 UTC | 13,922 | 572,783 | 946,629 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 14:34:55 UTC | 14,510 | 576,609 | 949,021 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 14:51:08 UTC | 15,043 | 593,481 | 959,004 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 15:06:11 UTC | 6,748 | 600,762 | 954,655 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 15:20:58 UTC | 6,525 | 607,400 | 949,706 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 15:26:45 UTC | 6,278 | 609,632 | 947,242 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 15:40:59 UTC | 5,528 | 615,049 | 941,206 | noop | sec=essentially_off, shield=True |
| 2026-12-22 15:55:58 UTC | 4,711 | 619,905 | 933,768 | noop | sec=essentially_off, shield=True |
| 2026-12-22 16:10:59 UTC | 4,143 | 624,294 | 925,842 | noop | sec=essentially_off, shield=True |
| 2026-12-22 16:36:17 UTC | 7,592 | 636,187 | 919,515 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 16:51:01 UTC | 7,294 | 643,579 | 916,653 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 17:05:57 UTC | 7,580 | 651,303 | 914,140 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 17:15:08 UTC | 7,565 | 656,026 | 912,611 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 17:31:03 UTC | 8,862 | 665,444 | 911,692 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 17:46:15 UTC | 7,651 | 673,406 | 909,447 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 17:58:55 UTC | 6,205 | 678,673 | 905,801 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 18:10:59 UTC | 8,211 | 685,537 | 904,846 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 18:25:58 UTC | 8,070 | 693,914 | 903,483 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 18:40:59 UTC | 8,064 | 702,316 | 902,180 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 18:49:20 UTC | 8,063 | 707,267 | 901,823 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 19:06:14 UTC | 7,931 | 716,622 | 900,282 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 19:21:00 UTC | 7,116 | 723,920 | 897,884 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 19:36:14 UTC | 7,172 | 731,440 | 895,451 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 19:36:50 UTC | 7,232 | 731,440 | 894,994 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 19:51:00 UTC | 8,226 | 739,842 | 894,517 | targeted_wave_shield | Targeted wave shield active (no under_attack); expr_len=2266 |
| 2026-12-22 20:05:58 UTC | 2,830 | 742,966 | 887,144 | noop | sec=essentially_off, shield=True |
| 2026-12-22 20:21:00 UTC | 2,752 | 745,824 | 879,594 | noop | sec=essentially_off, shield=True |
| 2026-12-22 20:41:00 UTC | 2,581 | 749,395 | 869,553 | noop | sec=essentially_off, shield=True |
| 2026-12-22 20:56:00 UTC | 2,849 | 752,333 | 862,543 | reverted_to_baseline | Traffic calm >= 60m; reverted to baseline targeted shield |
| 2026-12-22 21:11:06 UTC | 2,720 | 755,153 | 855,485 | noop | sec=essentially_off, shield=True |
| 2026-12-22 21:26:00 UTC | 2,720 | 757,938 | 848,699 | noop | sec=essentially_off, shield=True |
| 2026-12-22 21:41:01 UTC | 2,483 | 760,515 | 841,755 | noop | sec=essentially_off, shield=True |
| 2026-12-22 22:05:58 UTC | 2,828 | 765,353 | 831,169 | noop | sec=essentially_off, shield=True |
| 2026-12-22 22:20:59 UTC | 2,580 | 768,041 | 824,750 | noop | sec=essentially_off, shield=True |
| 2026-12-22 22:45:57 UTC | 2,836 | 772,721 | 814,606 | noop | sec=essentially_off, shield=True |
| 2026-12-22 23:01:00 UTC | 2,518 | 775,379 | 808,500 | noop | sec=essentially_off, shield=True |
| 2026-12-22 23:20:59 UTC | 2,915 | 779,355 | 801,054 | noop | sec=essentially_off, shield=True |
| 2026-12-22 23:35:59 UTC | 2,528 | 781,968 | 795,229 | noop | sec=essentially_off, shield=True |
| 2026-12-23 00:00:58 UTC | 2,535 | 66 | 95,040 | noop | sec=essentially_off, shield=True |
| 2026-12-23 00:15:58 UTC | 2,474 | 2,629 | 237,037 | noop | sec=essentially_off, shield=True |
| 2026-12-23 00:35:59 UTC | 2,598 | 6,794 | 271,800 | noop | sec=essentially_off, shield=True |
| 2026-12-23 00:50:59 UTC | 2,614 | 9,502 | 268,373 | noop | sec=essentially_off, shield=True |
| 2026-12-23 01:05:57 UTC | 2,964 | 12,543 | 273,805 | noop | sec=essentially_off, shield=True |
| 2026-12-23 01:21:00 UTC | 2,678 | 15,320 | 272,333 | noop | sec=essentially_off, shield=True |
| 2026-12-23 01:50:59 UTC | 2,604 | 21,053 | 273,127 | noop | sec=essentially_off, shield=True |
| 2026-12-23 02:05:58 UTC | 2,472 | 23,599 | 269,743 | noop | sec=essentially_off, shield=True |
| 2026-12-23 02:20:59 UTC | 2,677 | 26,363 | 269,268 | noop | sec=essentially_off, shield=True |
| 2026-12-23 02:41:00 UTC | 2,496 | 29,853 | 267,006 | noop | sec=essentially_off, shield=True |
| 2026-12-23 02:55:58 UTC | 2,540 | 32,458 | 265,610 | noop | sec=essentially_off, shield=True |
| 2026-12-23 03:10:59 UTC | 2,743 | 35,283 | 266,016 | noop | sec=essentially_off, shield=True |
| 2026-12-23 13:55:57 UTC | 1,507 | 140,794 | 242,527 | noop | sec=essentially_off, shield=True |
| 2026-12-23 14:10:57 UTC | 1,165 | 141,991 | 240,276 | noop | sec=essentially_off, shield=True |
| 2026-12-23 14:26:00 UTC | 1,018 | 143,043 | 237,853 | noop | sec=essentially_off, shield=True |
| 2026-12-23 14:45:59 UTC | 845 | 144,455 | 234,782 | noop | sec=essentially_off, shield=True |
| 2026-12-23 15:00:59 UTC | 1,275 | 145,759 | 232,956 | noop | sec=essentially_off, shield=True |
| 2026-12-23 15:15:57 UTC | 771 | 146,557 | 230,404 | noop | sec=essentially_off, shield=True |
| 2026-12-23 15:35:59 UTC | 985 | 148,004 | 227,701 | noop | sec=essentially_off, shield=True |
| 2026-12-23 15:51:00 UTC | 843 | 148,894 | 225,452 | noop | sec=essentially_off, shield=True |
| 2026-12-23 16:06:00 UTC | 858 | 149,847 | 223,371 | noop | sec=essentially_off, shield=True |
| 2026-12-23 16:21:04 UTC | 752 | 150,611 | 221,064 | noop | sec=essentially_off, shield=True |
| 2026-12-23 16:36:00 UTC | 1,031 | 151,652 | 219,254 | noop | sec=essentially_off, shield=True |
| 2026-12-23 16:51:00 UTC | 826 | 152,538 | 217,264 | noop | sec=essentially_off, shield=True |
| 2026-12-23 17:06:00 UTC | 1,091 | 153,652 | 215,650 | noop | sec=essentially_off, shield=True |
| 2026-12-23 17:21:00 UTC | 784 | 154,463 | 213,663 | noop | sec=essentially_off, shield=True |
| 2026-12-23 17:45:58 UTC | 925 | 155,969 | 210,695 | noop | sec=essentially_off, shield=True |
| 2026-12-23 18:00:59 UTC | 836 | 156,842 | 208,930 | noop | sec=essentially_off, shield=True |
| 2026-12-23 18:31:01 UTC | 1,637 | 159,717 | 207,010 | noop | sec=essentially_off, shield=True |
| 2026-12-23 18:46:00 UTC | 1,467 | 161,222 | 206,179 | noop | sec=essentially_off, shield=True |
| 2026-12-23 19:01:00 UTC | 1,134 | 162,377 | 204,927 | noop | sec=essentially_off, shield=True |
| 2026-12-23 19:21:02 UTC | 1,112 | 163,821 | 203,182 | noop | sec=essentially_off, shield=True |
| 2026-12-23 19:36:00 UTC | 856 | 164,713 | 201,687 | noop | sec=essentially_off, shield=True |
| 2026-12-23 20:06:14 UTC | 5,976 | 171,853 | 205,157 | noop | sec=essentially_off, shield=True |
| 2026-12-23 20:21:00 UTC | 5,037 | 177,042 | 208,795 | noop | sec=essentially_off, shield=True |
| 2026-12-23 20:35:57 UTC | 4,832 | 181,997 | 212,043 | noop | sec=essentially_off, shield=True |
| 2026-12-23 20:51:08 UTC | 5,586 | 187,818 | 216,168 | noop | sec=essentially_off, shield=True |
