(() => {
  // Runs only in the tab where the user invoked this extension.
  if (globalThis.studyAlongInstalled) return;
  globalThis.studyAlongInstalled = true;
  let current = null;
  chrome.runtime.onConnect.addListener((port) => {
    if (port.name !== "study" || port.sender.id !== chrome.runtime.id) return;
    if (current) current();
    const url = location.href.split("#")[0];
    const youtube = /(^|\.)youtube\.com$/.test(location.hostname);
    const video =
      document.querySelector("video.html5-main-video") ||
      [...document.querySelectorAll("video")].find(
        (v) => v.clientWidth && v.duration,
      );
    const article = document.querySelector(
      "#mw-content-text,article,main,[role=main]",
    );
    const id = youtube ? new URL(url).searchParams.get("v") : null;
    const source = video?.currentSrc;
    const revision =
      document.querySelector('meta[property="mw:revisionSHA1"]')?.content ||
      document
        .querySelector("#t-permalink a")
        ?.href.match(/[?&]oldid=(\d+)/)?.[1] ||
      "";
    const controller = new AbortController();
    const on = (el, key, fn) =>
      el.addEventListener(key, fn, { signal: controller.signal });
    let controlId = 0;
    let closed = false,
      running = false,
      epoch = 0,
      seq = 0,
      timer,
      lastSeek = 0;
    let audio,
      stream,
      proc,
      chunk = [],
      samples = 0,
      start = 0;
    let signal = "",
      lastCC = -Infinity,
      suspended = false,
      allowAudio = false;
    let frames = [],
      lastThumb,
      lastFrame = 0;
    const send = (msg) => {
      if (!closed) port.postMessage(msg);
    };
    const status = (text) => {
      if (text !== signal) {
        signal = text;
        send({ op: "signal", text });
      }
    };
    const clearAudio = () => {
      chunk = [];
      samples = 0;
    };
    function closeAudio() {
      if (proc) {
        proc.onaudioprocess = null;
        proc.disconnect();
      }
      stream?.getTracks().forEach((t) => t.stop());
      if (audio) audio.close().catch(() => {});
      audio = stream = proc = null;
      clearAudio();
    }
    function stop(reason) {
      if (closed) return;
      clearInterval(timer);
      controller.abort();
      closeAudio();
      frames = [];
      lastThumb = null;
      if (reason) send({ op: "end", text: reason });
      closed = true;
      current = null;
      port.disconnect();
    }
    current = () => stop("New invitation");
    port.onDisconnect.addListener(() => stop());
    if (
      (youtube && (!video || !id || location.pathname !== "/watch")) ||
      (!video && !article)
    ) {
      stop("Open a video or an article first.");
      return;
    }
    function valid() {
      if (closed) return false;
      if (
        document.hidden ||
        location.href.split("#")[0] !== url ||
        (video
          ? !video.isConnected ||
            (!youtube && source && source !== video.currentSrc)
          : !article.isConnected)
      ) {
        stop("Source changed or hidden · stopped");
        return false;
      }
      if (
        youtube &&
        (document.querySelector(".ad-showing,.ad-interrupting") ||
          (document
            .querySelector("#movie_player")
            ?.getAttribute("data-video-id") &&
            document
              .querySelector("#movie_player")
              .getAttribute("data-video-id") !== id))
      ) {
        if (!running) {
          stop(
            "Wait for the selected video to start, then open Study Along again.",
          );
          return false;
        }
        if (!suspended) {
          suspended = true;
          reset();
          closeAudio();
          status("Player transition · suspended");
        }
        return false;
      }
      suspended = false;
      return true;
    }
    function reset() {
      epoch++;
      clearAudio();
      frames = [];
      lastThumb = null;
      lastFrame = 0;
      lastCC = -Infinity;
      lastSeek = performance.now();
    }
    function caption() {
      for (const track of Array.from(video.textTracks || [])) {
        if (
          ["captions", "subtitles"].includes(track.kind) &&
          track.activeCues?.length
        ) {
          return Array.from(track.activeCues)
            .map((c) => c.text)
            .join(" ")
            .slice(0, 1500);
        }
      }
      if (youtube)
        return Array.from(
          document.querySelectorAll("#movie_player .ytp-caption-segment"),
        )
          .map((n) => n.textContent)
          .join(" ")
          .trim()
          .slice(0, 1500);
      return "";
    }
    function flush() {
      const end = video.currentTime;
      if (samples >= 4000 && end > start && end - start < 100) {
        const bytes = new Uint8Array(samples * 2);
        let cursor = 0;
        for (const block of chunk) {
          bytes.set(block, cursor);
          cursor += block.length;
        }
        let str = "";
        for (let i = 0; i < bytes.length; i += 8192)
          str += String.fromCharCode(...bytes.subarray(i, i + 8192));
        send({ op: "audio", pcm: btoa(str), epoch, start, end });
      }
      clearAudio();
    }
    function openAudio() {
      if (audio || !allowAudio || video.paused || video.seeking) return;
      try {
        stream = video.captureStream();
        if (!stream.getAudioTracks().length) throw Error();
        // Keep playback unchanged. Only the selected player's audio enters this graph.
        stream.getVideoTracks().forEach((t) => t.stop());
        audio = new AudioContext({ sampleRate: 16000 });
        const input = audio.createMediaStreamSource(stream);
        proc = audio.createScriptProcessor(4096, 1, 1);
        proc.onaudioprocess = (event) => {
          if (
            !valid() ||
            video.paused ||
            video.seeking ||
            performance.now() - lastCC < 2500
          )
            return;
          const values = event.inputBuffer.getChannelData(0);
          if (!samples)
            start = Math.max(
              0,
              video.currentTime - (values.length / 16000) * video.playbackRate,
            );
          const data = Int16Array.from(values, (x) =>
            Math.max(-32768, Math.min(32767, Math.round(x * 32767))),
          );
          chunk.push(new Uint8Array(data.buffer));
          samples += values.length;
          if (samples >= 16000 * 8) flush();
        };
        input.connect(proc);
        proc.connect(audio.destination);
        audio
          .resume()
          .catch(() => status("Play in the video tab or enable CC"));
      } catch {
        closeAudio();
        allowAudio = false;
        status("Player audio unavailable · enable CC");
      }
    }
    function passage() {
      const selected = getSelection();
      const quote =
        selected &&
        article.contains(selected.anchorNode) &&
        article.contains(selected.focusNode)
          ? selected.toString().trim().slice(0, 3200)
          : "";
      const headings = Array.from(article.querySelectorAll("h1,h2,h3,h4"));
      const heading = headings
        .filter((h) => h.getBoundingClientRect().top <= innerHeight * 0.35)
        .at(-1);
      const paragraphs = [];
      let length = 0;
      if (!quote)
        for (const node of article.querySelectorAll("p,li,pre")) {
          const r = node.getBoundingClientRect();
          if (r.top > innerHeight || r.bottom < 0 || !r.width || !r.height)
            continue;
          const text = node.innerText?.trim();
          if (text) {
            paragraphs.push(text);
            length += text.length;
          }
          if (length > 3000) break;
        }
      return {
        selected: !!quote,
        text: quote || paragraphs.join("\n").slice(0, 3200),
        anchor: heading?.id || heading?.querySelector("[id]")?.id || "",
        heading:
          heading?.innerText?.slice(0, 200) || document.title.slice(0, 200),
      };
    }
    function picture(force = false) {
      if (!video.videoWidth || video.readyState < 2) return;
      const canvas = document.createElement("canvas");
      try {
        canvas.width = 24;
        canvas.height = 14;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(video, 0, 0, 24, 14);
        const thumb = ctx.getImageData(0, 0, 24, 14).data;
        if (!force && lastThumb) {
          let diff = 0;
          for (let i = 0; i < thumb.length; i += 4)
            diff += Math.abs(thumb[i] - lastThumb[i]);
          if (diff < 24 * 14 * 6) return;
        }
        lastThumb = thumb;
        const scale = Math.min(
          1,
          1152 / video.videoWidth,
          720 / video.videoHeight,
        );
        canvas.width = video.videoWidth * scale;
        canvas.height = video.videoHeight * scale;
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const image = canvas.toDataURL("image/jpeg", 0.76).split(",")[1];
        if (image.length < 850000) {
          frames.push({
            image,
            at: video.currentTime,
            when: performance.now(),
          });
          frames = frames.slice(-8);
        }
      } catch {
        /* Cross-origin and protected frames are unavailable. */
      }
    }
    function sample() {
      if (!running || !valid()) return;
      const event = { op: "sample", epoch, seq: ++seq, at: 0 };
      if (!video) {
        send({ ...event, ...passage() });
        return;
      }
      if (video.seeking || video.readyState < 2) {
        status("Waiting for the player to load this moment…");
        return;
      }
      const now = performance.now();
      const cc = now - lastSeek > 500 || !lastSeek ? caption() : "";
      // Only trust an actual chapter track exposed by the selected player.
      // A caption, progress bar or pasted time code does not establish an end.
      const chapters = [...video.textTracks].find(
        (track) => track.kind === "chapters" && track.activeCues?.length === 1,
      );
      const cue = chapters?.activeCues[0];
      send({
        ...event,
        at: video.currentTime,
        duration: Number.isFinite(video.duration) ? video.duration : null,
        chapter: cue ? { start: cue.startTime, end: cue.endTime } : null,
        rate: video.playbackRate,
        playing: !video.paused && !video.ended,
        caption: cc,
      });
      if (cc) {
        lastCC = now;
        if (audio) closeAudio();
        status("Captions");
      } else if (now - lastCC > 2500) {
        openAudio();
        if (audio)
          status(
            audio.state === "running"
              ? "Player audio · local"
              : "Click play in the video tab to enable audio",
          );
        else if (!allowAudio) status("Enable captions for speech context");
        else if (video.paused)
          status("Paused · play a few seconds for speech context");
      }
      frames = frames.filter((f) => now - f.when < 45000);
      if (!video.paused && now - lastFrame >= 3000) {
        picture();
        lastFrame = now;
      }
    }
    on(document, "visibilitychange", () => {
      if (document.hidden) stop("Tab hidden · stopped");
    });
    on(window, "pagehide", () => stop("Page closed"));
    on(document, "yt-navigate-start", () => stop("Navigation · stopped"));
    if (video) {
      on(video, "seeking", () => {
        if (valid() && running) {
          reset();
          status("Waiting for the player to load this moment…");
          send({ op: "seeking" });
        }
      });
      on(video, "seeked", sample);
      on(video, "pause", () => {
        if (running && valid() && !video.seeking) {
          flush();
          sample();
        }
      });
      on(video, "play", sample);
      on(video, "ended", () => {
        if (valid()) {
          sample();
          stop("Video finished");
        }
      });
      on(video, "ratechange", () => {
        if (running && valid()) {
          flush();
          sample();
        }
      });
    }
    port.onMessage.addListener(async (msg) => {
      if (msg.op === "stop") {
        stop();
        return;
      }
      if (!valid()) return;
      if (msg.op === "start") {
        running = true;
        allowAudio = msg.audio;
        sample();
        timer = setInterval(sample, video ? 600 : 1800);
        return;
      }
      if (!running) return;
      if (msg.op === "evidence") {
        if (video) {
          video.pause();
          if (video.seeking || video.readyState < 2) {
            send({
              op: "error",
              request: msg.request,
              text: "Wait for the new frame to load, then ask again.",
            });
            return;
          }
          flush();
          sample();
          if (msg.textOnly) {
            send({ op: "evidence", epoch, request: msg.request });
            return;
          }
          const prior = frames
            .filter((f) => f.at < video.currentTime - 1)
            .at(-1);
          const before = frames.at(-1);
          picture(true);
          const current = frames.at(-1);
          const frame = msg.previous
            ? prior
            : current === before
              ? null
              : current;
          send({
            op: "evidence",
            epoch,
            image: frame?.image || "",
            frameAt: frame?.at,
            request: msg.request,
            previous: msg.previous,
          });
        } else {
          sample();
          send({ op: "evidence", epoch, request: msg.request });
        }
      }
      if (msg.op === "control") {
        const serial = ++controlId;
        const returning = msg.action === "revisit" || msg.action === "detour";
        try {
          if (!video) {
            const h = document.getElementById(msg.anchor);
            if (!h || !article.contains(h)) throw Error();
            h.scrollIntoView({ behavior: "instant" });
            const rect = h.getBoundingClientRect();
            if (rect.bottom < 0 || rect.top >= innerHeight) throw Error();
          } else if (msg.action === "play") await video.play();
          else if (msg.action === "pause") video.pause();
          else {
            const at = Number(msg.at);
            if (!Number.isFinite(at) || at < 0 || at > video.duration)
              throw Error();
            if (returning) video.pause();
            video.currentTime = at;
            const deadline = performance.now() + 8000;
            while (video.seeking || video.readyState < 2) {
              if (
                !valid() ||
                serial !== controlId ||
                performance.now() > deadline
              )
                throw Error();
              await new Promise((resolve) => setTimeout(resolve, 60));
            }
            if (
              !valid() ||
              serial !== controlId ||
              Math.abs(video.currentTime - at) >
                Math.max(3, video.playbackRate * 1.5)
            )
              throw Error();
            if (returning) {
              if (msg.action === "detour") video.playbackRate = msg.rate;
              await video.play();
              if (
                video.paused ||
                video.seeking ||
                Math.abs(video.currentTime - at) >
                  Math.max(2, video.playbackRate * 1.5)
              )
                throw Error();
            }
          }
          if (valid() && serial === controlId) {
            sample();
            send({
              op: "control",
              controlId: msg.controlId,
              text: "Player updated",
              action: msg.action,
              id: msg.id,
              at: video?.currentTime,
              rate: video?.playbackRate,
              anchor: msg.anchor,
            });
          }
        } catch {
          if (serial !== controlId) return;
          send({
            op: "error",
            controlId: msg.controlId,
            text: "Could not change position. Use the player directly.",
          });
        }
      }
    });
    if (valid())
      send({
        op: "source",
        source: {
          kind: video ? "video" : "article",
          url,
          title: document.title.slice(0, 220),
          revision,
          at: video?.currentTime || 0,
        },
      });
  });
})();
