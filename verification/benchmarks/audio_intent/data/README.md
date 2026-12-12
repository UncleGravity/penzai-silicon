# Car-intent clips

Both manifests reference the original Fish Speech recordings in `artifacts/ml/datasets/fish-intent/`. Paths are relative to the CSV. The SHA-256 on each row identifies the source WAV before resampling. The WAVs stay in the local artifact bundle. [Research input inventory](../../../../docs/research-inputs.md)

| Manifest | Use | Recordings |
| --- | --- | --- |
| [smoke.csv](smoke.csv) | Verify the two frozen models on three training clips. | Two commands and one unrelated sentence. The teacher triggers `acceleration` on “My appointment is on Tuesday.” The ternary model rejects it. The expected-action columns preserve both outcomes. |
| [dev.csv](dev.csv) | Compare candidates on the complete Fish v1 validation split. | Four recordings for each of 14 intents and 12 unrelated recordings, across 17 phrase families and two synthetic voices. |

The development rows share no voice, phrase family, transcript or recording ID with the Fish v1 training or test splits, or with the Fish v2 training or frozen test plans. Development includes every validation recording, including two flagged by the archived transcript screen for uncertain pronunciation. Repeated voices and paraphrases are correlated. Use these results to choose experiments and reserve the frozen test set for the selected candidate.

In the manifests, `unrelated` labels a clip without a target intent. A model's `no_action` decision means it rejected the clip.
