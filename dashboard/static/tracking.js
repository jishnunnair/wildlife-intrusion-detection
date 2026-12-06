const video = document.querySelector("#tracking-video");
const canvas = document.querySelector("#tracking-canvas");

if (video && canvas) {
    const ctx = canvas.getContext("2d");

    const colors = {
        critical: "#ff3030",
        high: "#ff8c00",
        medium: "#eab308",
        low: "#22c55e",
        unclassified: "#aaaaaa"
    };

    let frames = [];

    function draw() {
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const time = video.currentTime * 1000;
        let left = 0;
        let right = frames.length - 1;
        let current = null;

        while (left <= right) {
            const mid = Math.floor((left + right) / 2);

            if (frames[mid].time_ms <= time) {
                current = frames[mid];
                left = mid + 1;
            } else {
                right = mid - 1;
            }
        }

        if (current && time - current.time_ms <= 400) {
            for (const animal of current.animals) {
                const [x1, y1, x2, y2] = animal.box;
                const x = x1 * canvas.width;
                const y = y1 * canvas.height;
                const w = (x2 - x1) * canvas.width;
                const h = (y2 - y1) * canvas.height;

                const color = colors[animal.level] || "#aaaaaa";

                ctx.strokeStyle = color;
                ctx.lineWidth = 3;
                ctx.strokeRect(x, y, w, h);

                const label = `${animal.species.toUpperCase()} ${Math.round(animal.score * 100)}% | ID: ${animal.track ?? "-"} | ${animal.level.toUpperCase()}`;

                ctx.font = "bold 16px Arial";
                const width = ctx.measureText(label).width + 12;
                const labelY = Math.max(0, y - 24);

                ctx.fillStyle = color;
                ctx.fillRect(x, labelY, width, 24);

                ctx.fillStyle = "#000000";
                ctx.fillText(label, x + 6, labelY + 17);
            }
        }

        requestAnimationFrame(draw);
    }

    function resize() {
        if (!video.videoWidth || !video.videoHeight) return;

        const scale = Math.min(
            video.clientWidth / video.videoWidth,
            video.clientHeight / video.videoHeight
        );

        const w = video.videoWidth * scale;
        const h = video.videoHeight * scale;

        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;

        canvas.style.width = `${w}px`;
        canvas.style.height = `${h}px`;
        canvas.style.left = `${video.offsetLeft + (video.clientWidth - w) / 2}px`;
        canvas.style.top = `${video.offsetTop + (video.clientHeight - h) / 2}px`;
    }

    video.addEventListener("loadedmetadata", resize);
    new ResizeObserver(resize).observe(video);
    document.addEventListener("fullscreenchange", resize);

    if (video.readyState >= 1) resize();

    fetch(video.dataset.tracks)
        .then(response => {
            if (!response.ok) throw new Error("Timeline unavailable");
            return response.json();
        })
        .then(data => {
            frames = data.frames;
            requestAnimationFrame(draw);
        })
        .catch(error => console.warn(error.message));
}

const fullscreenButton = document.querySelector("#tracking-fullscreen");
const player = document.querySelector(".tracking-player");

if (fullscreenButton && player) {
    fullscreenButton.addEventListener("click", async () => {
        try {
            if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                await player.requestFullscreen();
            }
        } catch (error) {
            console.warn(error.message);
        }
    });

    document.addEventListener("fullscreenchange", () => {
        fullscreenButton.textContent = document.fullscreenElement
            ? "Exit fullscreen" : "Fullscreen";
    });
}
