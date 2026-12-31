/**
 * GitStore High-Resolution Share Poster Generator (HTML5 Canvas)
 * Supports Xiaohongshu Portrait (3:4) & Landscape Cover (16:9)
 */
(function () {
  const THEMES = {
    aurora: ["#1e1b4b", "#4f46e5", "#0891b2"],
    obsidian: ["#090d16", "#1e293b", "#334155"],
    sunset: ["#3b0764", "#be123c", "#ea580c"],
    emerald: ["#064e3b", "#059669", "#0284c7"],
  };

  function formatStars(n) {
    if (!n) return "0";
    if (n >= 10000) return (n / 1000).toFixed(1) + "k";
    if (n >= 1000) return (n / 1000).toFixed(1) + "k";
    return String(n);
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function wrapLines(ctx, text, maxWidth, maxLines) {
    // Tokenize into English words/spaces and individual CJK characters to avoid mid-word breaks
    const tokens = String(text || "").match(/[A-Za-z0-9_./:-]+\s*|\s+|[^\sA-Za-z0-9_./:-]/g) || [];
    const lines = [];
    let current = "";
    for (let i = 0; i < tokens.length; i++) {
      const tok = tokens[i];
      const test = current + tok;
      if (ctx.measureText(test).width > maxWidth && current.trim()) {
        lines.push(current.trimEnd());
        current = tok.trimStart();
        if (lines.length >= maxLines) break;
      } else {
        current = test;
      }
    }
    if (current.trim() && lines.length < maxLines) {
      lines.push(current.trimEnd());
    }
    const joined = lines.join("");
    if (lines.length === maxLines && String(text || "").replace(/\s+/g, "").length > joined.replace(/\s+/g, "").length) {
      lines[maxLines - 1] = lines[maxLines - 1].replace(/\s*$/, "").slice(0, -1) + "…";
    }
    return lines;
  }

  window.renderShareCard = function (canvas, item, options) {
    const ratio = (options && options.ratio) || "portrait";
    const themeKey = (options && options.theme) || "aurora";
    const colors = THEMES[themeKey] || THEMES.aurora;

    const W = ratio === "portrait" ? 900 : 1200;
    const H = ratio === "portrait" ? 1200 : 675;
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");

    // Background Gradient
    const grad = ctx.createLinearGradient(0, 0, W, H);
    grad.addColorStop(0, colors[0]);
    grad.addColorStop(0.55, colors[1]);
    grad.addColorStop(1, colors[2]);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // Subtle decorative glow circles
    ctx.save();
    ctx.globalAlpha = 0.16;
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(W * 0.88, H * 0.12, W * 0.28, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(W * 0.1, H * 0.9, W * 0.22, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // Inner Glass Card
    const pad = ratio === "portrait" ? 54 : 48;
    const cardW = W - pad * 2;
    const cardH = H - pad * 2;
    ctx.save();
    roundRect(ctx, pad, pad, cardW, cardH, 36);
    ctx.fillStyle = "rgba(10, 15, 30, 0.72)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
    ctx.stroke();
    ctx.restore();

    const innerX = pad + 54;
    const innerW = cardW - 108;
    let y = pad + 66;

    // Top Eyebrow Pill
    const pillText = item.verified ? "🏆 GitStore 官方认证 · 傻瓜式一键安装" : "🔥 GitHub 开源宝藏推荐 · GitStore";
    ctx.font = "bold 24px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
    const pillW = ctx.measureText(pillText).width + 44;
    roundRect(ctx, innerX, y, pillW, 48, 24);
    ctx.fillStyle = "rgba(99, 102, 241, 0.35)";
    ctx.fill();
    ctx.fillStyle = "#e0e7ff";
    ctx.fillText(pillText, innerX + 22, y + 32);

    // Stars badge on top right
    const starText = `★ ${formatStars(item.stars)} Stars`;
    const starW = ctx.measureText(starText).width + 38;
    roundRect(ctx, pad + cardW - 54 - starW, y, starW, 48, 24);
    ctx.fillStyle = "rgba(251, 191, 36, 0.22)";
    ctx.fill();
    ctx.fillStyle = "#fde68a";
    ctx.fillText(starText, pad + cardW - 54 - starW + 19, y + 32);

    y += ratio === "portrait" ? 112 : 92;

    // Project Title (auto-fit font size so 12-16 char titles don't orphan 1 character onto line 2)
    ctx.fillStyle = "#ffffff";
    const titleStr = String(item.name || item.repo || "");
    const titleSize = ratio === "portrait" ? (titleStr.length >= 13 && titleStr.length <= 18 ? 48 : 54) : 48;
    ctx.font = `800 ${titleSize}px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif`;
    const titleLines = wrapLines(ctx, titleStr, innerW, 2);
    for (const line of titleLines) {
      ctx.fillText(line, innerX, y);
      y += ratio === "portrait" ? titleSize + 18 : 60;
    }

    // Repo Slug
    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 26px Consolas, monospace";
    ctx.fillText(`github.com/${item.id}`, innerX, y);
    y += ratio === "portrait" ? 64 : 50;

    // Tagline / Description
    ctx.fillStyle = "#e2e8f0";
    ctx.font = `500 ${ratio === "portrait" ? 32 : 28}px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif`;
    const descLines = wrapLines(ctx, item.tagline || item.description, innerW, ratio === "portrait" ? 4 : 3);
    for (const line of descLines) {
      ctx.fillText(line, innerX, y);
      y += ratio === "portrait" ? 48 : 42;
    }

    y += 22;

    // Feature Tags
    const tags = [
      item.category_label || "开源神器",
      item.language && item.language !== "Unknown" ? item.language : null,
      item.success_rate ? `安装成功率 ${item.success_rate}%` : "支持智能安装分析",
      ...(item.tags || []).slice(0, 3),
    ].filter(Boolean);

    let tx = innerX;
    ctx.font = "600 22px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
    for (const tag of tags) {
      const tw = ctx.measureText(tag).width + 32;
      if (tx + tw > innerX + innerW) {
        tx = innerX;
        y += 52;
      }
      roundRect(ctx, tx, y, tw, 40, 12);
      ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
      ctx.fill();
      ctx.fillStyle = "#f8fafc";
      ctx.fillText(tag, tx + 16, y + 28);
      tx += tw + 12;
    }

    // Highlight Box (Portrait only for rich storytelling)
    if (ratio === "portrait") {
      y += 96;
      const boxH = 190;
      roundRect(ctx, innerX, y, innerW, boxH, 22);
      ctx.fillStyle = "rgba(16, 185, 129, 0.12)";
      ctx.fill();
      ctx.strokeStyle = "rgba(16, 185, 129, 0.35)";
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.fillStyle = "#34d399";
      ctx.font = "700 26px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      ctx.fillText("⚡ 为什么推荐用 GitStore 一键装？", innerX + 28, y + 48);

      ctx.fillStyle = "#e2e8f0";
      ctx.font = "500 23px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      ctx.fillText("✓ 自动隔离沙箱环境，绝不弄乱电脑配置", innerX + 28, y + 96);
      ctx.fillText("✓ 内置国内高速镜像源，告别下载卡顿失败", innerX + 28, y + 134);
      ctx.fillText("✓ 支持一键启动、查看日志与无残留彻底卸载", innerX + 28, y + 172);
    }

    // Footer Brand Bar
    const footY = pad + cardH - (ratio === "portrait" ? 44 : 48);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.15)";
    ctx.beginPath();
    ctx.moveTo(innerX, footY - (ratio === "portrait" ? 66 : 42));
    ctx.lineTo(innerX + innerW, footY - (ratio === "portrait" ? 66 : 42));
    ctx.stroke();

    const tr = window.t || ((k) => k);
    const titleSub = tr("poster_title_sub");
    const rightTip = tr("poster_tagline");

    if (ratio === "portrait") {
      ctx.fillStyle = "#ffffff";
      ctx.font = "800 26px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      ctx.fillText(titleSub, innerX, footY - 30);

      ctx.fillStyle = "#94a3b8";
      ctx.font = "500 21px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      ctx.fillText(rightTip, innerX, footY + 4);
    } else {
      ctx.fillStyle = "#ffffff";
      ctx.font = "800 26px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      ctx.fillText(titleSub, innerX, footY);

      ctx.fillStyle = "#94a3b8";
      ctx.font = "500 21px -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif";
      const rtw = ctx.measureText(rightTip).width;
      ctx.fillText(rightTip, innerX + innerW - rtw, footY);
    }
  };
})();
