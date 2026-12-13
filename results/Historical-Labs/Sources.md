# Historical laboratory sources

**13 results from three samples.** The November 2026 filenames record the download dates.

The tables below use the original lab units and ranges. [Results](../../results.md) uses the protocol’s colour scale and display precision. The labs supplied no high or low flags.

## Collection dates

| Collection date | Unique results | Source reconciliation |
| :--- | ---: | :--- |
| 2015-01-14 | 7 | Three reports and one CSV cover a single sample. Panel reported 14 January, homocysteine 15 January, vitamin D 16 January. Collection time unknown (recorded as `00:00`). |
| 2022-03-17 | 1 | Two reports, an English certificate and a CDA cover one swab at 19:32:48. The lab issued its report that evening and the main report followed on 18 March. |
| 2023-10-02 | 5 | One lipid panel collected at 10:02. The PDF, CDA and CSV agree apart from LDL rounding. |

Matching reports date the two CSVs. Fasting status is unknown for both serum panels.

## 2015-01-14 serum results

| Report marker | Result | Source unit | Source reference / interpretation | Primary source page |
| :--- | ---: | :--- | :--- | :--- |
| Sodium | 141 | mmol/l | 136 - 145 | `wyniki-21_11_2026-16_16_31.pdf`, page 1 |
| Potassium | 4.2 | mmol/l | 3.5 - 5.1 | Same page |
| Calcium, total | 9.9 | mg/dl | 8.4 - 10.2 | Same page |
| Insulin | 16.4 | µIU/ml | 2.6 - 24.9 | Same page |
| Ferritin | 118.3 | ng/ml | 30.0 - 400.0 | Same page |
| Homocysteine | 10.74 | µmol/l | 0.00 - 12.00 | `wyniki-21_11_2026-16_16_25.pdf`, page 1 |
| Vitamin D, 25-OH | 18.40 | ng/ml | Deficiency &lt;10; insufficient 10-30; sufficient 30-100; toxicity &gt;100 | `wyniki-21_11_2026-16_16_21.pdf`, page 1 |

The CSV calls 25-OH vitamin D `Witamina D3 metabolit 25(OH)`. It appears under Vitamin D3. Insulin used chemiluminescence and ferritin used Roche Cobas electrochemiluminescence. No paired glucose result for HOMA-IR.

## 2022-03-17 SARS-CoV-2 RT-PCR

| Report marker | Result | Source unit | Source reference | Primary source page |
| :--- | :--- | :--- | :--- | :--- |
| SARS-CoV-2 RT-PCR | Negative | None printed | None printed | `wyniki-21_11_2026-16_17_33.pdf`, page 1 |

The lab reported `Negatywny` (negative).

The CDA specimen time comes from `documentationOf/serviceEvent/effectiveTime`. The document itself dates to 2025.

## 2023-10-02 serum lipid panel

| Report marker | Result | Source unit | Source reference / recommendation | Method |
| :--- | ---: | :--- | :--- | :--- |
| Total cholesterol | 125 | mg/dl | 115 - 190 | Enzymatic-colorimetric, Cobas Pure |
| HDL cholesterol | 41 | mg/dl | &gt;40 | Enzymatic-colorimetric, Cobas Pure |
| Non-HDL cholesterol | 84 | mg/dl | &lt;130 moderate risk; &lt;100 high risk; &lt;85 very high risk; &lt;70 extreme risk | Calculated by the laboratory from measured values |
| LDL cholesterol | 73 | mg/dl | &lt;115 low risk; &lt;100 moderate risk; &lt;70 high risk; &lt;55 very high risk; &lt;40 extreme risk | Calculated by the laboratory using Friedewald |
| Triglycerides | 54 | mg/dl | &lt;150 fasting; &lt;175 non-fasting | Enzymatic-colorimetric, Cobas Pure |

Page 1 of `wyniki-21_11_2026-16_17_59.pdf` contains all five results, including the lab’s calculated LDL and non-HDL.

**LDL** · The report uses 73mg/dl from the PDF and CDA. The CSV gives the same result to two decimal places (`73,20` = 73.20mg/dl).

The listed cholesterol targets depend on cardiovascular risk. The report assigns no risk category.

## Source inventory

**Privacy** · The original files retain patient identifiers. The tables above omit them.

| Original filename | Pages | Collection | SHA-256 |
| :--- | :--- | :--- | :--- |
| [wyniki-21_11_2026-16_16_21.pdf](../wyniki-21_11_2026-16_16_21.pdf) | 1 | 2015-01-14 | `6a4160e4c4bf79f3167d67025e6e44660e9e096d98ee11fbc2c887f91a65b39c` |
| [wyniki-21_11_2026-16_16_25.pdf](../wyniki-21_11_2026-16_16_25.pdf) | 1 | 2015-01-14 | `5fc83fc3b93a378503559f2f645ccce8b5bb503bb04c9e5c7b7f65486ed1384c` |
| [wyniki-21_11_2026-16_16_31.pdf](../wyniki-21_11_2026-16_16_31.pdf) | 1 | 2015-01-14 | `0429e0a5129ceeb0c634488e13c574b13cd28b73abfa926d5a716145e552c9ae` |
| [wyniki-21_11_2026-16_17_1.csv](../wyniki-21_11_2026-16_17_1.csv) | CSV | 2015-01-14, matched | `81889e636e3a13b940821435191bceee1ca8d3f560203d80d55c5f2c2b4ff88a` |
| [wyniki-21_11_2026-16_17_30.cda](../wyniki-21_11_2026-16_17_30.cda) | CDA | 2022-03-17 | `4919aba282ef62e01ec00124077c2fc50d476766f1691a65bf8647069c3c281c` |
| [wyniki-21_11_2026-16_17_33.pdf](../wyniki-21_11_2026-16_17_33.pdf) | 1 | 2022-03-17 | `2525c99217a1e566167a09892cc585b4f848a0fe440e25e36ffada6b54013d69` |
| [wyniki-21_11_2026-16_17_35.pdf](../wyniki-21_11_2026-16_17_35.pdf) | 1 | 2022-03-17 | `6feda5e6659ad55846b931f2ec67ae2a09369d9a3c739970f7b38a4209621e9c` |
| [wyniki-21_11_2026-16_17_37.pdf](../wyniki-21_11_2026-16_17_37.pdf) | 1 | 2022-03-17 | `5d68c28de8b9e3092ba9615a02a9b41eb4ffcc846e3b42d804eda3b2c1a10570` |
| [wyniki-21_11_2026-16_17_59.pdf](../wyniki-21_11_2026-16_17_59.pdf) | 2 | 2023-10-02 | `f1f681e06a23b2c2b6a43f4900bcaf4a817a8f048c40cb8e7783f86803f13b99` |
| [wyniki-21_11_2026-16_18_1.cda](../wyniki-21_11_2026-16_18_1.cda) | CDA | 2023-10-02 | `845e713b531eea9b1a85bcd61e90af533557e7ca2b8783cc9b27967a20e2c4c5` |
| [wyniki-21_11_2026-16_18_3.csv](../wyniki-21_11_2026-16_18_3.csv) | CSV | 2023-10-02, matched | `dd00b2b90c577526bec4be8b0a7982fcc9f50804ff99b1772a876b65178f91b9` |

## Verification

Checked the eight rendered PDF pages against the CSVs and CDA records. Some PDFs had unreliable text extraction.
