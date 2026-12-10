# Xorloom 十五刀（定长梳状块 + 异或校验带）

| 刀号 | 代码 | 切口 |
| --- | --- | --- |
| 1 | width_gt_buffer | 块宽大于缓冲 |
| 2 | negative_width | 负块宽 |
| 3 | xor_lane_shift | 异或校验列错位 |
| 4 | tooth_overlap | 梳齿重叠双写 |
| 5 | half_stitch | 块间缝合半刀 |
| 6 | xor_truncated | 校验带截断 |
| 7 | endian_width | 端序块宽误读 |
| 8 | trailing_garbage | 尾随垃圾 |
| 9 | tooth_oob | 齿号越界 |
| 10 | version_unregistered | 版本未登记 |
| 11 | padding_lie | 对齐填充谎称 |
| 12 | boundary_break | 断在齿边界 |
| 13 | loom_contention | 双织机争用 |
| 14 | log_half_write | 织造日志半写恢复 |
| 15 | thermal_over | 温升内存越阈齐套绿 |

母仓行为：`POST /api/cuts/NN/run` 一律 `pending`，默认不写正式切削册。

例外（xorloom-08）：第 8 刀已落地路径甲「尾随垃圾禁吞」。
`POST /api/cuts/08/run` 对样例流走 `tail_guard` 同源仲裁，含尾返回 `rejected`、
净流返回 `clean`，均不写正式册；投喂入口对含尾流返回 422 且四面零增，
废块匣硬拒 `trailing_garbage` 收纳，温升板含垃圾不标绿。