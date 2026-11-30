# Railhead damage levels

Open **Inspection desk → Graded examples**. Each button runs the included classifier on a different reference image. The page shows the published label separately. A squat is a defect on the rail’s running surface. The model distinguishes an ordinary squat pattern from a severe squat pattern. A joint has its own category. A clear-surface prediction only applies to the visible squat pattern.

Open **Photo review** to upload a roughly square, monochrome, top-down close-up of one rail, with the rail running vertically through the frame. The automatic estimate covers the whole image. On any photo, select a numbered area to enlarge the pixels inside the box, inspect its position and record your own grade. You can use “Cannot tell” when the view is inconclusive. Each visual grade has a reviewer, timestamp and note. Revisiting that saved check restores the observation for that exact area. Signed report grades and same-location measurement priorities retain separate labels. The share of pixels covered by a box cannot establish the physical damage size.

## Training and evaluation

Original data come from Aydin, Akin and Karakose’s *Defect classification based on deep features for railway tracks in sustainable transportation*. Images.rar contains 492 Healthy, 408 Joint, 608 Squats and 330 SSquats images. SSquats denotes severe squats. The Squats class has no finer severity grade. The images form a separate collection from the general track archive. [Authors’ repository](https://github.com/ilhanaydintr/RailDefectDetection) · [Original paper](https://doi.org/10.1016/j.asoc.2021.107706) · [Class definitions, section 3.1](https://doi.org/10.3390/app14156467)

To reproduce the weights, download Images.rar from the repository, extract it, and run this command in the project folder with your dataset path.

```powershell
.\.venv\Scripts\python.exe scripts\train_railhead.py "C:\datasets\RailSurfaceDataset"
```

The classifier learns from texture, intensity and spatial gradient features. It uses extremely randomized trees. Identical reduced images (including flips) and frames with the same filename prefix and 40-frame number block stay together when assigning splits. The model uses pixels alone at inference. We used 1,097 training, 357 validation and 384 test images. Source-route identifiers are unavailable. Related frames may span different blocks. The results describe this research collection and have no independent field validation.

A separate classifier learns the appearance of suitable views using the railhead training images and 650 general track photos from the original archive’s training directory. The app also checks colour, aspect ratio and minimum image dimensions. It withholds an estimate when the view score falls below 0.85 or the pattern score falls below 0.55. Decision-tree votes are uncalibrated. The view check can still accept an unrelated monochrome scene.

| Test result | Value |
|---|---:|
| Four-way classification before filtering | 347 / 384 |
| Macro-F1 before filtering | 0.904 |
| Photos receiving a displayed estimate | 353 / 384 |
| Correct displayed estimates | 340 / 353 |
| Severe-squat estimates displayed on severe-labeled photos | 52 / 66 |

Of 66 severe-labeled images, the app displayed another pattern on two and withheld an estimate on twelve. The view classifier rejected all 310 general photographs in the archive's test/images folder. Those photographs have no squat-severity labels. See models/railhead_metrics.json for the measured split results.

## Teaching image credits

The four examples are crops of the first image in each row of Figure 6 from *An Improved Target Network Model for Rail Surface Defect Detection*, Ye Zhang, Tianshi Feng, Yating Song, Yuhang Shi and Guoqiang Cai, 2024. Crops were converted to grayscale. They illustrate the interface and do not form an independent validation set. [Original figure](https://mdpi-res.com/applsci/applsci-14-06467/article_deploy/html/images/applsci-14-06467-g006-550.jpg) · [Article](https://doi.org/10.3390/app14156467) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
