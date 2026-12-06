const district = document.querySelector("#upload-district");
const region = document.querySelector("#upload-region");
const masks = document.querySelector("#upload-masks");

function updateRegions() {
    for (const option of region.options) {
        if (!option.value) continue;
        option.disabled = option.dataset.district !== district.value;
        option.hidden = option.disabled;
    }
    if (region.selectedOptions[0]?.disabled) region.value = "";
    region.required = Boolean(district.value);
    masks.required = Boolean(district.value);
}

district.addEventListener("change", updateRegions);
updateRegions();
