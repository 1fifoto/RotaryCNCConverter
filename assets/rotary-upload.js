(() => {
  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  const selectedFile = document.getElementById("selectedFile");
  const clearButton = document.getElementById("clearButton");
  const summary = document.getElementById("summary");

  let isConverting = false;

  function setSummary(message, kind = "") {
    summary.textContent = message;
    summary.className = `summary${kind ? ` ${kind}` : ""}`;
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");

    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();

    URL.revokeObjectURL(url);
  }

  async function convertFile(file) {
    if (isConverting) {
      return;
    }

    if (!file.name.endsWith(".NC")) {
      setSummary("Please choose a file whose name ends exactly in .NC.", "error");
      selectedFile.textContent = "No file selected.";
      dropZone.classList.remove("file-selected");
      return;
    }

    isConverting = true;
    selectedFile.textContent = `${file.name} (${Math.ceil(file.size / 1024)} KB)`;
    dropZone.classList.add("file-selected");
    setSummary("Uploading and converting...");

    const formData = new FormData();
    formData.set("cnc_file", file, file.name);

    try {
      const response = await fetch("./convert.py", {
        method: "POST",
        body: formData
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(errorText || `Server returned HTTP ${response.status}.`);
      }

      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const filenameMatch = disposition.match(/filename="([^"]+)"/i);
      const fallbackName = file.name.replace(/\.NC$/, ".mmg");
      const filename = filenameMatch ? filenameMatch[1] : fallbackName;

      downloadBlob(blob, filename);
      setSummary(`Converted ${file.name} and downloaded ${filename}.`, "success");
    } catch (error) {
      setSummary(`Conversion failed: ${error.message}`, "error");
    } finally {
      isConverting = false;
      fileInput.value = "";
    }
  }

  dropZone.addEventListener("click", () => {
    if (!isConverting) {
      fileInput.click();
    }
  });

  dropZone.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && !isConverting) {
      event.preventDefault();
      fileInput.click();
    }
  });

  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files.length > 0
      ? fileInput.files[0]
      : null;

    if (file) {
      convertFile(file);
    }
  });

  for (const eventName of ["dragenter", "dragover"]) {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();

      if (!isConverting) {
        dropZone.classList.add("drag-over");
      }
    });
  }

  for (const eventName of ["dragleave", "drop"]) {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();
      dropZone.classList.remove("drag-over");
    });
  }

  dropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer.files && event.dataTransfer.files.length > 0
      ? event.dataTransfer.files[0]
      : null;

    if (file) {
      convertFile(file);
    }
  });

  clearButton.addEventListener("click", () => {
    fileInput.value = "";
    selectedFile.textContent = "No file selected.";
    dropZone.classList.remove("file-selected");
    setSummary("Ready. Choose or drop a .NC file.");
  });
})();
