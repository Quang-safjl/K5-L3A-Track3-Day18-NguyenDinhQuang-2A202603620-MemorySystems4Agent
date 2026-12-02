Offline mode | compact_threshold_tokens=600 | compact_keep_messages=4

## Standard benchmark (10 conversations, 101 turns, 14 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2645 | 14668 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2980 | 22555 | 1.00 | 5.00 | 290 | 0 |

## Long-context stress benchmark (1 conversations, 16 turns, 3 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2684 | 22712 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2739 | 9012 | 1.00 | 5.00 | 230 | 9 |
