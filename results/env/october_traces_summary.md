# Environment results (test split)

Source: `results/env/october_traces.jsonl`. Brackets are 95% bootstrap intervals over datasets.

| policy              |   datasets |   episodes | reward               | recall            | precision         |   steps | invalid actions   |   tokens |
|:--------------------|-----------:|-----------:|:---------------------|:------------------|:------------------|--------:|:------------------|---------:|
| claude_no_tools     |         28 |         28 | 0.64 [0.43, 0.86]    | 0.60 [0.46, 0.73] | 1.00 [1.00, 1.00] |     1   | 0.0%              |     1438 |
| claude_tools        |         28 |         28 | 0.74 [0.48, 1.03]    | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] |     7.6 | 0.0%              |     8508 |
| claude_tools_verify |         28 |         28 | 0.65 [0.40, 0.91]    | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] |     9.5 | 0.0%              |    17200 |
| qwen_no_tools       |         28 |         28 | -0.21 [-0.57, 0.14]  | 0.37 [0.22, 0.52] | 0.39 [0.21, 0.57] |     1   | 0.0%              |      764 |
| qwen_tools          |         24 |         24 | -0.90 [-1.44, -0.34] | 0.50 [0.32, 0.67] | 0.48 [0.28, 0.68] |    18.2 | 0.0%              |    56116 |
| qwen_tools_verify   |          6 |          6 | -2.68 [-3.20, -2.10] | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] |    51.3 | 0.0%              |   344834 |
| rules               |         28 |         28 | 0.82 [0.57, 1.11]    | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] |     6   | 0.0%              |        0 |

## Failure categories (number of episodes)

|                                                             |   claude_no_tools |   claude_tools |   claude_tools_verify |   qwen_no_tools |   qwen_tools |   qwen_tools_verify |   rules |
|:------------------------------------------------------------|------------------:|---------------:|----------------------:|----------------:|-------------:|--------------------:|--------:|
| false alarm                                                 |                 0 |              0 |                     0 |              17 |           13 |                   1 |       0 |
| missed: called the tool but did not report it               |                 0 |              0 |                     0 |               0 |            8 |                   3 |       0 |
| missed: never called the tool that shows it                 |                12 |              0 |                     0 |              16 |            3 |                   0 |       0 |
| reported batch confound without comparing batch and patient |                 5 |              0 |                     0 |              21 |           17 |                   1 |       0 |
| same call repeated 3+ times                                 |                 0 |              0 |                     0 |               0 |           17 |                   6 |       0 |
