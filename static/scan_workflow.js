(() => {
  const dialog = document.querySelector("[data-camera-dialog]");
  if (dialog) {
    const video = dialog.querySelector("video");
    const status = dialog.querySelector("[data-camera-status]");
    const take = dialog.querySelector("[data-camera-take]");
    let stream, generation = 0;
    dialog.addEventListener("close", () => {
      generation++;
      if (stream) stream.getTracks().forEach(t => t.stop());
      stream = null;
      video.srcObject = null;
      take.disabled = true;
    });
    document.querySelector("[data-camera-open]").addEventListener("click", async () => {
      dialog.showModal();
      const current = ++generation;
      status.textContent = "Allow camera access to preview the photo.";
      try {
        const media = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:"environment"}},audio:false});
        if (!dialog.open || current !== generation) {media.getTracks().forEach(t => t.stop()); return;}
        stream = media;
        video.srcObject = stream;
        await video.play();
        if (!dialog.open || current !== generation) return;
        take.disabled = false;
        status.textContent = "Frame the finding, then choose Use this photo.";
      } catch {
        if (dialog.open && current === generation) status.textContent = "Camera unavailable. Allow camera access on localhost or HTTPS, or close this window and choose a photo.";
      }
    });
    dialog.querySelector("[data-camera-close]").addEventListener("click", () => dialog.close());
    take.addEventListener("click", () => {
      if (!video.videoWidth) return;
      const canvas = document.createElement("canvas");
      const scale = Math.min(1,1920 / Math.max(video.videoWidth,video.videoHeight));
      canvas.width = Math.round(video.videoWidth * scale);
      canvas.height = Math.round(video.videoHeight * scale);
      canvas.getContext("2d").drawImage(video,0,0,canvas.width,canvas.height);
      canvas.toBlob(blob => {
        if (!blob || !dialog.open) return;
        const transfer = new DataTransfer();
        transfer.items.add(new File([blob],"field-inspection.jpg",{type:"image/jpeg"}));
        const input = document.getElementById("image-input");
        input.files = transfer.files;
        input.dispatchEvent(new Event("change",{bubbles:true}));
        dialog.close();
      },"image/jpeg",0.9);
    });
  }
  const engineer = document.querySelector('select[name="engineer_id"]');
  if (engineer) {
    const submit = engineer.form.querySelector('button[type="submit"]');
    const update = () => {submit.textContent = engineer.value ? "Save and assign finding" : "Save finding";};
    engineer.addEventListener("change", update);
    update();
  }
  const locate = document.querySelector("[data-device-location]");
  if (locate) locate.addEventListener("click", () => {
    const fields = locate.form.elements;
    const status = locate.form.querySelector("[data-location-status]");
    if (!navigator.geolocation) {status.textContent = "Enter coordinates from your field log."; return;}
    locate.disabled = true;
    status.textContent = "Getting device location…";
    navigator.geolocation.getCurrentPosition(({coords}) => {
      fields.lat.value = coords.latitude.toFixed(6);
      fields.lng.value = coords.longitude.toFixed(6);
      fields.coordinate_source.value = "Device location (reported accuracy " + Math.round(coords.accuracy) + " m)";
      locate.disabled = false;
      status.textContent = "Check that this is where the photo was taken.";
    }, () => {
      locate.disabled = false;
      status.textContent = "Location unavailable. Enter coordinates from your field log.";
    }, {enableHighAccuracy:true,timeout:12000,maximumAge:0});
  });
})();
