import html


def base_layout(title: str, body: str, extra_head: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)}</title>
  <style>
    :root {{
      --bg: #0f172a;
      --card: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
      --success: #10b981;
      --danger: #ef4444;
      --border: #334155;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      justify-content: center;
      align-items: center;
      padding: 16px;
      line-height: 1.5;
    }}
    .card {{
      width: 100%;
      max-width: 440px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 24px;
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.35);
    }}
    h1 {{ font-size: 1.35rem; margin-bottom: 8px; text-align: center; }}
    p.sub {{ color: var(--muted); font-size: 0.92rem; text-align: center; margin-bottom: 20px; }}
    .btn {{
      display: block;
      width: 100%;
      padding: 13px 16px;
      border-radius: 10px;
      border: none;
      font-size: 1rem;
      font-weight: 600;
      text-align: center;
      text-decoration: none;
      cursor: pointer;
      margin-bottom: 12px;
      transition: background 0.15s ease;
    }}
    .btn-primary {{ background: var(--primary); color: #fff; }}
    .btn-primary:hover {{ background: var(--primary-hover); }}
    .btn-success {{ background: var(--success); color: #fff; }}
    .btn-outline {{
      background: transparent;
      color: var(--text);
      border: 1px solid var(--border);
    }}
    .btn-outline:hover {{ background: #273549; }}
    .badge {{
      display: inline-block;
      background: #0f172a;
      border: 1px solid var(--border);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.8rem;
      color: var(--muted);
      margin-bottom: 14px;
    }}
    .code-box {{
      background: #0f172a;
      border: 2px dashed var(--success);
      border-radius: 12px;
      padding: 16px;
      text-align: center;
      font-size: 1.65rem;
      font-weight: 800;
      letter-spacing: 3px;
      color: var(--success);
      margin: 16px 0;
      user-select: all;
    }}
    .alert-err {{
      background: rgba(239, 68, 68, 0.12);
      border: 1px solid var(--danger);
      color: #fca5a5;
      padding: 14px;
      border-radius: 10px;
      font-size: 0.92rem;
      margin-bottom: 16px;
    }}
    .divider {{
      border-top: 1px solid var(--border);
      margin: 18px 0;
    }}
    .links-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }}
    .note {{
      font-size: 0.8rem;
      color: var(--muted);
      text-align: center;
      margin-top: 8px;
    }}
  </style>
  {extra_head}
</head>
<body>
  <div class="card">
    {body}
  </div>
</body>
</html>"""


def render_home_page(app_name: str, apk_url: str, group_url: str, guide_url: str) -> str:
    apk_btn = (
        f'<a href="{html.escape(apk_url)}" class="btn btn-primary">Tải File APK ({html.escape(app_name)})</a>'
        if apk_url
        else '<button class="btn btn-primary" onclick="alert(\'Link tải APK sẽ được cập nhật sớm!\')">Tải File APK (Đang cập nhật)</button>'
    )
    group_btn = (
        f'<a href="{html.escape(group_url)}" target="_blank" class="btn btn-outline">Nhóm Hỗ Trợ</a>'
        if group_url
        else '<button class="btn btn-outline" onclick="alert(\'Link nhóm sẽ được cập nhật sớm!\')">Nhóm Hỗ Trợ</button>'
    )
    guide_btn = (
        f'<a href="{html.escape(guide_url)}" target="_blank" class="btn btn-outline">Hướng Dẫn</a>'
        if guide_url
        else '<button class="btn btn-outline" onclick="alert(\'Mở app bấm Lấy thêm Credit để bắt đầu!\')">Hướng Dẫn</button>'
    )

    body = f"""
    <div style="text-align:center;"><span class="badge">Phiên bản Android</span></div>
    <h1>{html.escape(app_name)}</h1>
    <p class="sub">Trợ lý quét câu hỏi nhanh bằng AI ngay trên màn hình. Để nhận Credit miễn phí, hãy mở app và bấm <b>Lấy thêm Credit</b>.</p>
    {apk_btn}
    <div class="links-row">
      {group_btn}
      {guide_btn}
    </div>
    <p class="note">Mỗi lần vượt 2 link nhận 10 Credit (giải được 5 câu).</p>
    """
    return base_layout(app_name, body)


def render_select_provider_page(
    app_name: str,
    uid: str,
    reward_credits: int,
    has_layma: bool,
    has_link4m: bool,
    apk_url: str,
    group_url: str,
) -> str:
    uid_short = html.escape(uid[:10] + "..." if len(uid) > 10 else uid)
    uid_esc = html.escape(uid)

    buttons = ""
    if has_layma:
        buttons += f'<a href="/start?uid={uid_esc}&provider=layma" class="btn btn-primary">Vượt qua Layma.net (2 Link)</a>'
    if has_link4m:
        buttons += f'<a href="/start?uid={uid_esc}&provider=link4m" class="btn btn-success">Vượt qua Link4m.com (2 Link)</a>'
    if not buttons:
        buttons = '<div class="alert-err">Chưa cấu hình API Token cho Layma hoặc Link4m trên server.</div>'

    footer_links = ""
    if apk_url or group_url:
        apk_tag = f'<a href="{html.escape(apk_url)}" class="btn btn-outline">Tải APK</a>' if apk_url else ""
        grp_tag = f'<a href="{html.escape(group_url)}" target="_blank" class="btn btn-outline">Nhóm Hỗ Trợ</a>' if group_url else ""
        footer_links = f'<div class="divider"></div><div class="links-row">{apk_tag}{grp_tag}</div>'

    body = f"""
    <div style="text-align:center;"><span class="badge">Mã máy: {uid_short}</span></div>
    <h1>Nhận +{reward_credits} Credit</h1>
    <p class="sub">Chọn 1 nhà cung cấp bên dưới và vượt lần lượt 2 link bằng tay để nhận mã Code (hiệu lực 5 phút).</p>
    {buttons}
    <p class="note">Lưu ý: Không dùng tool/script bypass, hệ thống sẽ tự kiểm tra thời gian thực và chặn nếu phát hiện gian lận.</p>
    {footer_links}
    """
    return base_layout(f"Nhận Credit - {app_name}", body)


def render_step2_page(app_name: str, sig_1: str, provider_label: str) -> str:
    body = f"""
    <div style="text-align:center;"><span class="badge">Hoàn thành bước 1/2</span></div>
    <h1>Xác nhận qua Link 2</h1>
    <p class="sub">Bạn đã vượt xong Link 1 ({html.escape(provider_label)}) hợp lệ. Bấm nút bên dưới để qua Link 2 lấy Code.</p>
    <a href="/go-step2?sig={html.escape(sig_1)}" class="btn btn-primary">Tiếp tục Link 2/2</a>
    <p class="note">Vượt xong Link 2 bạn sẽ được chuyển về trang nhận mã.</p>
    """
    return base_layout(f"Bước 2/2 - {app_name}", body)


def render_verify_page(app_name: str, turnstile_site_key: str) -> str:
    turnstile_script = (
        '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>'
        if turnstile_site_key
        else ""
    )
    turnstile_widget = (
        f'<div class="cf-turnstile" data-sitekey="{html.escape(turnstile_site_key)}" style="display:flex;justify-content:center;margin:16px 0;"></div>'
        if turnstile_site_key
        else '<p class="note" style="margin-bottom:14px;">(Chế độ chưa gắn Turnstile)</p>'
    )

    body = f"""
    <div style="text-align:center;"><span class="badge">Hoàn thành bước 2/2</span></div>
    <h1>Xác nhận nhận Code</h1>
    <p class="sub">Xác minh bên dưới để hệ thống tạo mã nhận Credit riêng cho thiết bị của bạn.</p>

    <div id="claim-section">
      {turnstile_widget}
      <button id="btn-claim" class="btn btn-success" onclick="claimCode()">Tạo Mã Code Ngay</button>
      <div id="err-box" class="alert-err" style="display:none;"></div>
    </div>

    <div id="result-section" style="display:none;">
      <p class="sub" style="margin-bottom:4px;">Mã của bạn (có hiệu lực trong <b>5 phút</b>):</p>
      <div id="code-text" class="code-box">--------</div>
      <a id="deeplink-btn" href="#" class="btn btn-primary">Mở App Nhận Ngay</a>
      <button class="btn btn-outline" onclick="copyCode()">Sao Chép Mã</button>
      <p class="note">Chỉ máy vừa bấm lấy link mới nhập được mã này.</p>
    </div>

    <script>
      async function claimCode() {{
        const btn = document.getElementById('btn-claim');
        const errBox = document.getElementById('err-box');
        errBox.style.display = 'none';
        btn.disabled = true;
        btn.innerText = 'Đang tạo mã...';

        let cfToken = '';
        const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
        if (cfInput) cfToken = cfInput.value;

        try {{
          const res = await fetch('/api/claim-code', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ cf_turnstile_response: cfToken }})
          }});
          const data = await res.json();
          if (!res.ok || !data.ok) {{
            throw new Error(data.message || 'Không thể tạo mã, vui lòng thử lại.');
          }}
          document.getElementById('claim-section').style.display = 'none';
          document.getElementById('result-section').style.display = 'block';
          document.getElementById('code-text').innerText = data.code;
          document.getElementById('deeplink-btn').href = data.deeplink;
        }} catch (e) {{
          errBox.innerText = e.message;
          errBox.style.display = 'block';
          btn.disabled = false;
          btn.innerText = 'Tạo Mã Code Ngay';
          if (window.turnstile) window.turnstile.reset();
        }}
      }}

      function copyCode() {{
        const code = document.getElementById('code-text').innerText;
        navigator.clipboard.writeText(code).then(() => {{
          alert('Đã sao chép mã: ' + code);
        }});
      }}
    </script>
    """
    return base_layout(f"Nhận Mã Code - {app_name}", body, extra_head=turnstile_script)


def render_error_page(app_name: str, title: str, message: str, retry_url: str = "/") -> str:
    body = f"""
    <div style="text-align:center;"><span class="badge">Thông báo hệ thống</span></div>
    <h1>{html.escape(title)}</h1>
    <div class="alert-err">{html.escape(message)}</div>
    <a href="{html.escape(retry_url)}" class="btn btn-primary">Quay Lại Thử Lại</a>
    """
    return base_layout(f"Lỗi - {app_name}", body)