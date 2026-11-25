# VieNeu output validation

- Result: **PASS**.
- Ground-truth Central set: 30 dialogues (13 male, 17 female). Production WAVs match all 30 expected IDs with no extras.
- Every WAV is mono, 48,000 Hz, PCM-16, finite, and non-silent.
- All 30 production segment sidecars match ground-truth turn count, sequence, and exact source text.
- Four voice samples generated: Quang S\u01a1n, Ng\u1ecdc Tr\u00e2n, Th\u1ee5c \u0110oan, and Th\u00f9y Dung.
- Eight comparison WAVs cover four dialogues with two agent presets. Both variants match the same source turns. Th\u1ee5c \u0110oan comparison WAVs reuse byte-identical production output; Th\u00f9y Dung variants were separately synthesized.
- Pause between production turns: 300 ms.
- Production duration: 1,556.69 seconds (25.94 minutes); range: 15.10\u2013155.83 seconds. Weighted inference RTF: 0.493.
- One first attempt at S073-3 stopped at a peak of 1.010; resume completed it. Final published files required zero clipped samples. Recovered attempts: 1.
- No original WAVs existed under `dataset/generated/` before generation, so no backup or replacement was possible. Production outputs are under `dataset/generated/audio_vieneu/v3turbo/`.
- Accent quality is not inferred from preset metadata; listening is still required to judge it. Peak RAM was not measured.
