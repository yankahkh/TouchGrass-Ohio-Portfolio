(() => {
  const base = "/api/community";
  let identity;
  let savedTrails;

  async function json(path, method = "GET", payload) {
    const headers = {};
    const options = {method, headers, credentials: "same-origin"};
    if (method !== "GET") {
      const info = await sessionInfo();
      headers["X-CSRF-Token"] = info.csrf;
      if (payload instanceof FormData) options.body = payload;
      else {
        headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(payload ?? {});
      }
    }
    const response = await fetch(path, options);
    let result;
    try { result = await response.json(); }
    catch { throw Error("The server did not return a valid response."); }
    if (!response.ok) throw Error(result.error || "Request failed.");
    return result;
  }

  function sessionInfo(refresh = false) {
    if (refresh || !identity) {
      identity = json(base + "/session").catch(error => {
        identity = undefined;
        throw error;
      });
    }
    return identity;
  }

  async function saved() {
    if (!savedTrails) {
      savedTrails = sessionInfo().then(({user}) => user?.verified ?
        json(base + "/favorites").then(r => new Set(r.favorites.map(x => x.trail_id))) : new Set());
      savedTrails.catch(() => { savedTrails = undefined; });
    }
    return savedTrails;
  }

  function element(tag, contents, attrs = {}) {
    const node = document.createElement(tag);
    if (contents !== undefined && contents !== null) node.textContent = contents;
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
    return node;
  }

  function reportError(error) {
    const notice = document.querySelector("#notice") || document.querySelector("#community-feedback");
    if (notice) {
      notice.textContent = error.message;
      notice.dataset.error = "true";
    }
  }

  function favoriteButton(trailId) {
    const button = element("button", "", {class: "trail-heart", type: "button", "data-trail-id": trailId});
    function show(button, state) {
      button.textContent = state ? "♥" : "♡";
      button.setAttribute("aria-pressed", String(state));
      button.setAttribute("aria-label", state ? "Remove from favorites" : "Save to favorites");
      button.title = button.getAttribute("aria-label");
    }
    show(button, false);
    saved().then(values => show(button, values.has(trailId))).catch(() => {});
    button.onclick = async () => {
      button.disabled = true;
      try {
        const {user} = await sessionInfo();
        if (!user?.verified) {
          location.href = "/community/account?next=" + encodeURIComponent(location.pathname + location.search);
          return;
        }
        const values = await saved();
        const result = await json(base + "/favorites/" + trailId, "PUT", {saved: !values.has(trailId)});
        if (result.saved) values.add(trailId);
        else values.delete(trailId);
        for (const heart of document.querySelectorAll(`button[data-trail-id="${trailId}"]`)) show(heart, result.saved);
        document.dispatchEvent(new CustomEvent("favoriteschange", {detail: trailId}));
      } catch (error) { reportError(error); }
      finally { button.disabled = false; }
    };
    return button;
  }

  const links = [
    ["Home", "/"], ["Explore Trails", "/#explore"], ["Recommendations", "/community/recommendations"],
    ["Feed", "/community/feed"], ["My Favorites", "/community/favorites"], ["Friends", "/community/friends"],
    ["My Hikes", "/community/my-hikes"],
  ];
  const accountLinks = [
    ["My Profile", "/community/profile"], ["Account Settings", "/community/account"],
    ["Privacy Settings", "/community/privacy"],
  ];
  const link = (label, href) => element("a", label, {href});

  function mountNav(user) {
    const header = document.querySelector(".header-inner");
    if (!header) return;
    header.querySelector(".header-tag")?.remove();
    [...header.querySelectorAll(":scope > a:not(.brand)")].forEach(item => item.remove());
    header.querySelector(".community-links")?.remove();
    const navigation = element("nav", null, {class: "community-links", "aria-label": "Main navigation"});
    for (const [label, href] of links) {
      const item = link(label, href);
      if (location.pathname + location.hash === href) item.setAttribute("aria-current", "page");
      navigation.append(item);
    }
    if (!user) navigation.append(link("Sign in", "/community/account"));
    else {
      const bell = link("🔔" + (user.unread ? " " + user.unread : ""), "/community/notifications");
      bell.setAttribute("aria-label", user.unread ? "Notifications, " + user.unread + " unread" : "Notifications");
      navigation.append(bell);
      const details = element("details");
      const summary = element("summary");
      if (user.avatar) summary.append(element("img", null, {class: "account-avatar", src: base + "/avatar/" + user.id, alt: ""}));
      summary.append(document.createTextNode("@" + user.username));
      const menu = element("div", null, {class: "account-menu"});
      for (const item of accountLinks) menu.append(link(...item));
      if (user.role === "admin" || user.role === "moderator") menu.append(link("Admin Dashboard", "/community/admin"));
      const logout = element("button", "Log out", {type: "button", class: "social-button"});
      logout.onclick = async () => {
        try {
          await json(base + "/logout", "POST");
          location.href = "/";
        } catch (error) { reportError(error); }
      };
      menu.append(logout);
      details.append(summary, menu);
      navigation.append(details);
    }
    header.append(navigation);
  }

  window.TouchGrass = {base, element, link, json, sessionInfo, favoriteButton, reportError, mountNav};

  mountNav(null);
  sessionInfo().then(({user}) => mountNav(user)).catch(() => {});
  json(base + "/site").then(({settings}) => {
    if (settings.site_title) {
      const brand = document.querySelector(".brand");
      if (brand) brand.textContent = "✳ " + settings.site_title;
    }
    const hero = document.querySelector(".hero .container");
    if (settings.announcement && hero) hero.append(element("p", settings.announcement, {class: "hero-description"}));
  }).catch(() => {});
})();
