# Automatic surface grades

From **Inspection desk**, choose any archive image or upload a photo and select **Scan photo**. The application estimates the overall appearance of the top running surface on the authors’ eight-level scale. Each new photo check stores the grade or the reason a grade could not be returned. For a numeric result it also stores a preview of the region that went into the model. Existing checks are assessed from their saved photograph when opened.

## Training source and scope

The shipped model uses the authors’ published TTC fold 1 weights from *Deep Learning-based Rail Surface Condition Evaluation*, by Shilin Hu, Ke Ma, Sagnik Das, Dichang Zhang and Dimitris Samaras, ICCV Workshops 2025. The authors trained on expert-graded rail surface images. Level 0 describes a surface without visible defects. Level 7 describes severe surface deterioration. The intermediate values are ordered categories. Differences of two grades do not represent a particular change in millimetres.

The RailReCheck photo archive has inspection boxes and defect group IDs. It supplies no expert surface grades for local training or accuracy evaluation. The ground-truth boxes and the RED/YEL labels from the separate measurement data do not enter the surface grading model. The estimate covers the visible rail top. Fasteners, joint integrity, internal defects and safe operating conditions require separate evidence.

[Published research](https://openaccess.thecvf.com/content/ICCV2025W/VISION%2725/html/Hu_Deep_Learning-based_Rail_Surface_Condition_Evaluation_ICCVW_2025_paper.html) · [Severity scale and examples](https://openaccess.thecvf.com/content/ICCV2025W/VISION%2725/supplemental/Hu_Deep_Learning-based_Rail_ICCVW_2025_supplemental.pdf) · [Source code and checkpoint download](https://github.com/cvlab-stonybrook/RailEval)

## Running the model

The application loads three ONNX files through OpenCV on the CPU. The MobileNetV2 segmentation model identifies a possible rail surface, the learned spatial transformer aligns the surface, and the ResNet18 classifier selects one of eight grades from the aligned image pixels. The selected class is independent of filenames, source labels, detector counts and manual grades.

The conversion loaded the original `latest_net_seg.pth`, `latest_net_stn.pth` and `latest_net_cls.pth` from `ckpt/TTC_1` with strict state-dictionary checks. ONNX opset 13 stores the larger weights at half precision and casts them back to float for computation. The desktop adaptation resizes photos to the model’s input grids, aligns the running surface, then resamples the model’s centre crop to 448 × 448. The screenshot preview preserves the crop’s pre-resampling proportions.

To help with archive photography, the app checks for a connected band of visible rail, sufficient rail coverage in the final crop, adequate resolution, contrast and exposure. It also tries a quarter-turn when localization fails. These image checks decide whether to display an estimate. The severity class comes from the classifier. The checks can accept an unsuitable view or reject a usable one. Zooming, lighting, differences in camera angle and surface contamination can affect the output.

## Verifying the installation

Run `python -m unittest discover -s tests -v` from the project folder. The surface-scan regression test uses the real local weights and real archive photos, an uploaded image with a different filename, and images that should receive no numeric grade. These are integration checks. Confirming the accuracy of a grade would require independent expert labels for these photos.

Across all 300 images in the local test split, the scan produced 108 estimates and withheld 192. Among the 108 estimates, the model predicted level 0 for 76 views, level 4 for 5, and level 5 for 27. This is prediction coverage and the distribution of model outputs. Local grade accuracy remains unmeasured. In a separate check, the desktop model and the original PyTorch pipeline both predicted grade 5 on photo 204 and grade 0 on photo 176.
