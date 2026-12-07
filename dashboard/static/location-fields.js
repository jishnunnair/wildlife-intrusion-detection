for (const group of document.querySelectorAll("[data-location-fields]")) {
    const [state, ...children] = group.querySelectorAll("select");
    function update() {
        let parent = state;
        for (const child of children) {
            for (const option of child.options) {
                if (option.value) option.disabled = option.hidden = option.dataset.parent !== parent.value;
            }
            if (child.selectedOptions[0]?.disabled) child.value = "";
            child.disabled = !parent.value;
            child.required = Boolean(parent.value);
            parent = child;
        }
    }
    group.addEventListener("change", update);
    update();
}
