(() => {
  const {base, element: el, link, json, sessionInfo, favoriteButton, reportError, mountNav} = TouchGrass;
  const api = (url, method, body) => json(base + url, method, body);
  const outlet = document.querySelector("#content");
  const title = document.querySelector("#page-title");
  const notice = document.querySelector("#notice");
  const search = new URLSearchParams(location.search);
  const route = location.pathname.split("/").filter(Boolean).slice(1);
  let user;
  let catalog;

  function message(value) {
    notice.textContent = value || "";
    notice.dataset.error = "false";
  }

  function setTitle(value) {
    title.textContent = value;
    document.title = value + " | TouchGrass Ohio";
  }

  function card(...nodes) {
    const item = el("article", null, {class: "social-card"});
    item.append(...nodes);
    return item;
  }

  function section(parent, name, children, empty = "Nothing to show yet.", grid = false) {
    const group = el("section");
    group.append(el("h2", name));
    const body = el("div", null, grid ? {class: "social-grid"} : {});
    body.append(...(children.length ? children : [el("p", empty, {class: "social-muted"})]));
    group.append(body);
    parent.append(group);
    return group;
  }

  function bar(...children) {
    const row = el("div", null, {class: "social-bar"});
    row.append(...children);
    return row;
  }

  function button(label, task, primary = false) {
    const node = el("button", label, {class: "social-button" + (primary ? " primary" : ""), type: "button"});
    node.onclick = async () => {
      node.disabled = true;
      try { await task(); }
      catch (error) { reportError(error); }
      finally { node.disabled = false; }
    };
    return node;
  }

  function control(name, label, options = {}) {
    const wrapper = el("label", label, options.type === "checkbox" ? {class: "check-field"} : {});
    const {type = "text", value, choices, ...attrs} = options;
    const input = el(choices ? "select" : type === "textarea" ? "textarea" : "input", null, {name, ...attrs});
    if (choices) {
      for (const [id, text] of choices) input.append(new Option(text, id));
    } else if (type !== "textarea") input.type = type;
    if (type === "checkbox") input.checked = !!value;
    else if (value != null) input.value = value;
    wrapper.append(input);
    return wrapper;
  }

  function values(form) {
    const payload = Object.fromEntries(new FormData(form));
    for (const input of form.querySelectorAll("input[type=checkbox]")) payload[input.name] = input.checked;
    return payload;
  }

  function form(fields, label, submit) {
    const node = el("form", null, {class: "social-form"});
    const save = el("button", label, {class: "social-button primary", type: "submit"});
    node.append(...fields, save);
    node.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try { await submit(values(node), node); }
      catch (error) { reportError(error); }
      finally { save.disabled = false; }
    };
    return node;
  }

  function paginator(parent, count, render) {
    const current = Number(search.get("page") || 1);
    const nav = bar();
    const go = (label, page) => {
      nav.append(button(label, () => {
        search.set("page", page);
        history.replaceState(null, "", location.pathname + "?" + search.toString());
        return render();
      }));
    };
    if (current > 1) go("Previous page", current - 1);
    if (count === 30) go("Next page", current + 1);
    parent.append(nav);
  }

  function timestamp(value) {
    return value ? new Date(value).toLocaleString() : "";
  }

  async function refresh() {
    user = (await sessionInfo(true)).user;
    mountNav(user);
  }

  function userRequired() {
    if (user?.verified) return true;
    outlet.replaceChildren(card(el("p", user ? "Verify your email to use community features." :
      "Sign in to save trails and join the TouchGrass Ohio community."),
    link(user ? "Open account settings" : "Sign in or register",
      "/community/account?next=" + encodeURIComponent(location.pathname + location.search))));
    return false;
  }

  function password(name = "password", label = "Password", mode = "current-password", required = true) {
    return control(name, label, {type: "password", autocomplete: mode, minlength: 12, maxlength: 128,
      ...(required ? {required: ""} : {})});
  }

  function email(value = "") {
    return control("email", "Email address", {type: "email", value, autocomplete: "email", maxlength: 254, required: ""});
  }

  async function signIn(payload, staff) {
    await api("/login", "POST", {...payload, admin: staff});
    await refresh();
    const next = search.get("next");
    if (user.verified && next && /^\/(?![\/\\])/.test(next) && new URL(next, location.origin).origin === location.origin) {
      location.assign(next);
      return;
    }
    message("Signed in.");
    await (staff ? adminPage() : accountPage());
  }

  function loginForm(staff) {
    return form([control("identity", "Email or username", {required: "", maxlength: 254, autocomplete: "username"}),
      password()], "Sign in", payload => signIn(payload, staff));
  }

  async function accountPage() {
    setTitle(user ? "Account settings" : "Your TouchGrass account");
    outlet.replaceChildren();
    const token = /^(verify|reset):([A-Za-z0-9_-]+)$/.exec(location.hash.slice(1));
    if (token) {
      const [, purpose, value] = token;
      setTitle(purpose === "verify" ? "Verify your email" : "Reset your password");
      outlet.append(card(form(purpose === "reset" ? [password("password", "New password", "new-password")] : [],
        purpose === "reset" ? "Save new password" : "Verify email", async payload => {
          const result = await api("/token/" + purpose, "POST", {...payload, token: value});
          history.replaceState(null, "", location.pathname + location.search);
          await refresh();
          message(result.message);
          return accountPage();
        })));
      return;
    }
    if (!user) {
      section(outlet, "Sign in", [card(loginForm(false))]);
      section(outlet, "Create an account", [card(form([
        email(), control("username", "Username", {required: "", pattern: "[A-Za-z0-9_]{3,32}", autocomplete: "username"}),
        password("password", "Password", "new-password"),
      ], "Register", async payload => {
        const result = await api("/register", "POST", payload);
        await refresh();
        message(result.message);
        await accountPage();
      }))]);
      section(outlet, "Forgot your password?", [card(form([email()], "Send reset link", async payload => {
        message((await api("/forgot", "POST", payload)).message);
      }))]);
      return;
    }
    if (!user.verified) {
      outlet.append(card(el("p", "Your email address is pending verification."), button("Resend verification email",
        async () => message((await api("/resend", "POST")).message))));
    }
    section(outlet, "Update credentials", [card(form([
      email(user.email), password("current_password", "Current password"),
      password("password", "New password (optional)", "new-password", false),
    ], "Save changes", async payload => {
      message((await api("/account", "PUT", payload)).message);
      await refresh();
      await accountPage();
    }))]);
    if (user.role !== "admin") section(outlet, "Delete account", [card(form([
      password("current_password", "Confirm with your password"),
    ], "Permanently delete account", async payload => {
      if (!confirm("Permanently delete your account, favorites and hiking posts?")) return;
      await api("/account", "DELETE", payload);
      location.href = "/";
    }))]);
  }

  const profileFields = [
    ["display_name", "Display name", 80], ["age", "Age", 3], ["sex", "Sex", 60],
    ["occupation", "Occupation", 100], ["bio", "Biography", 600], ["location", "City or general location", 100],
    ["experience", "Hiking experience", 40], ["activities", "Preferred activities", 150],
    ["difficulty", "Preferred difficulty", 50], ["preferred_park", "Preferred park", 150],
  ];
  const notificationKinds = [
    ["friend_request", "Friend requests"], ["friend_accepted", "Accepted friend requests"], ["friends_hike", "Friends' hikes"],
    ["invite", "Hike invitations"], ["join_request", "Requests to join your hike"], ["participation", "Participation decisions"],
    ["comment", "Comments"], ["like", "Likes"], ["reminder", "Reminders"], ["event_change", "Event changes and cancellations"],
    ["warning", "Account warnings"],
  ];

  function uploadForm(path, label) {
    return form([control("image", label + " (JPEG, PNG or WebP, up to 2 MB)",
      {type: "file", accept: "image/jpeg,image/png,image/webp", required: ""})], "Upload", async (_, node) => {
      message((await api(path, "PUT", new FormData(node))).message);
      await refresh();
      await render();
    });
  }

  async function profilePage(privacy = false) {
    setTitle(privacy ? "Privacy settings" : "My profile");
    outlet.replaceChildren();
    if (!user) return userRequired();
    const p = user.profile;
    if (!privacy) {
      if (user.avatar) outlet.append(el("img", null, {src: base + "/avatar/" + user.id, class: "social-avatar", alt: "Profile picture"}));
      outlet.append(el("p", "@" + user.username));
      const fields = profileFields.map(([key, label, max]) => control(key, label + " (optional)", {
        type: key === "bio" ? "textarea" : key === "age" ? "number" : "text", value: p[key], maxlength: max,
        ...(key === "age" ? {min: 13, max: 120} : {}),
      }));
      fields.push(control("miles", "Preferred distance (miles)", {type: "number", min: ".1", max: 500, step: ".1", value: p.miles}));
      outlet.append(card(form(fields, "Save profile", async payload => {
        message((await api("/profile", "PUT", {...p, ...payload})).message);
        await refresh();
        await profilePage();
      })), card(uploadForm("/avatar", "Profile picture")));
      if (user.verified) appendProfile(outlet, await api("/profiles/" + user.id), true);
      return;
    }
    const visible = el("fieldset");
    visible.append(el("legend", "Show these fields to people who can see my profile"));
    for (const [key, label] of profileFields) {
      visible.append(control("show_" + key, label, {type: "checkbox", value: p.visible_fields?.includes(key)}));
    }
    const options = el("fieldset");
    options.append(el("legend", "Mute these notifications"));
    for (const [key, label] of notificationKinds) {
      options.append(control("mute_" + key, label, {type: "checkbox", value: p.muted?.includes(key)}));
    }
    outlet.append(card(form([
      control("visibility", "Profile audience", {value: p.visibility || "public",
        choices: [["public", "Community members"], ["friends", "Friends only"], ["private", "Only me"]]}),
      control("discoverable", "Show me in Discover People", {type: "checkbox", value: p.discoverable ?? true}),
      control("share_favorites", "Share favorite trails with people who can see my profile", {type: "checkbox", value: p.share_favorites}),
      control("track_views", "Use my trail views for recommendations", {type: "checkbox", value: p.track_views ?? true}),
      control("email_notifications", "Email me about notifications", {type: "checkbox", value: p.email_notifications}),
      visible, options,
    ], "Save privacy settings", async payload => {
      payload.visible_fields = profileFields.map(([key]) => key).filter(key => payload["show_" + key]);
      payload.muted = notificationKinds.map(([key]) => key).filter(key => payload["mute_" + key]);
      message((await api("/profile", "PUT", {...p, ...payload})).message);
      await refresh();
    })));
  }

  function appendProfile(parent, profile, own = false) {
    if (!own) {
      if (profile.avatar) parent.append(el("img", null, {src: base + "/avatar/" + profile.id, class: "social-avatar", alt: "Profile picture"}));
      parent.append(el("p", "@" + profile.username));
      for (const [key, label] of profileFields) {
        if (key !== "display_name" && profile.profile[key]) parent.append(el("p", label + " · " + profile.profile[key]));
      }
      parent.append(bar(reportButton("user", profile.id), friendButton("Block", profile.id, "block",
        () => { location.href = "/community/friends"; })));
    }
    parent.append(el("p", profile.friend_count + " friends · Joined " + timestamp(profile.joined)));
    if (profile.favorites) section(parent, "Favorite trails", profile.favorites.map(t =>
      card(link(t.trail_name, "/trail/" + t.trail_id))), "No saved trails.", true);
    for (const [label, state] of [["Upcoming hikes", "upcoming"], ["Hiking posts", "past"], ["Completed hikes", "completed"]]) {
      const hikes = profile.hikes.filter(e => state === "completed" ? e.state === state :
        e.state !== "completed" && (new Date(e.starts_at) > new Date()) === (state === "upcoming"));
      section(parent, label, hikes.map(e => card(link(e.title, "/community/event/" + e.id), el("p", timestamp(e.starts_at)))));
    }
  }

  function friendButton(label, id, action, after) {
    return button(label, async () => {
      if (action === "block" && !confirm("Block this person and remove the connection?")) return;
      message((await api("/friends/" + id + "/" + action, "POST")).message);
      await after();
    });
  }

  function reportButton(kind, target) {
    return button("Report", async () => {
      const reason = prompt("Why are you reporting this?");
      if (reason?.trim()) message((await api("/reports", "POST", {kind, target, reason})).message);
    });
  }

  async function friendsPage() {
    setTitle("Friends");
    if (!userRequired()) return;
    const [groups, found] = await Promise.all([api("/friends?page=" + (search.get("page") || 1)),
      api("/people?" + search)]);
    outlet.replaceChildren();
    const list = (rows, actions) => rows.map(person => card(
      link(person.profile?.display_name || "@" + person.username, "/community/person/" + person.id),
      el("p", "@" + person.username, {class: "social-muted"}),
      bar(...actions.map(([label, action]) => friendButton(label, person.id, action, friendsPage)),
        ...(actions[0][1] === "unblock" ? [] : [reportButton("user", person.id)]))
    ));
    section(outlet, "My Friends", list(groups.friends, [["Remove", "remove"], ["Block", "block"]]), "No friends added.", true);
    section(outlet, "Friend Requests", list(groups.incoming, [["Accept", "accept"], ["Decline", "decline"], ["Block", "block"]]), "No incoming requests.", true);
    section(outlet, "Sent Requests", list(groups.sent, [["Cancel", "cancel"]]), "No pending requests.", true);
    const discover = section(outlet, "Discover People", [], "");
    const content = discover.lastElementChild;
    content.replaceChildren(form([
      control("q", "Search name or username", {type: "search", value: search.get("q") || ""}),
    ], "Search", async payload => {
      search.set("q", payload.q);
      search.set("page", "1");
      history.replaceState(null, "", location.pathname + "?" + search);
      await friendsPage();
    }));
    const grid = el("div", null, {class: "social-grid"});
    grid.append(...list(found.people, [["Send friend request", "request"], ["Block", "block"]]));
    content.append(found.people.length ? grid : el("p", "No matching hikers."));
    section(outlet, "Blocked People", list(groups.blocked, [["Unblock", "unblock"]]), "No blocked accounts.", true);
    paginator(outlet, Math.max(found.people.length, groups.friends.length + groups.incoming.length + groups.sent.length,
      groups.blocked.length), friendsPage);
  }

  function trailCatalog() {
    catalog ??= json("/api/trails").then(result => result.trails);
    return catalog;
  }

  function trailCard(t, plan = false) {
    const row = card();
    if (t.image_url) row.append(el("img", null, {src: t.image_url, class: "social-image", loading: "lazy", alt: ""}));
    const name = el("h3");
    if (t.archived) name.textContent = t.trail_name || "Archived trail";
    else name.append(link(t.trail_name || "Unnamed trail", "/trail/" + t.trail_id));
    row.append(bar(name, favoriteButton(t.trail_id)));
    row.append(el("p", [t.park_name, t.length_miles != null ? Number(t.length_miles).toFixed(2) + " mi" : "",
      t.difficulty, t.category].filter(Boolean).join(" · ")));
    if (t.park_distance_miles != null) row.append(el("p", t.park_distance_miles + " mi away (park estimate)", {class: "social-muted"}));
    if (t.reason) row.append(el("p", t.reason, {class: "social-muted"}));
    if (t.archived) row.append(el("p", "Archived", {class: "social-muted"}));
    else if (plan) row.append(link("Plan a hike", "/community/new-hike?trail=" + t.trail_id));
    return row;
  }

  const asTokens = values => String(values || "").split(",").map(x => x.trim()).filter(Boolean);
  function choices(items) { return [["", "Any"], ...[...new Set(items)].sort().map(value => [value, value])]; }

  async function favoritesPage() {
    setTitle("My Favorites");
    if (!userRequired()) return;
    const [{favorites}, trails] = await Promise.all([api("/favorites"), trailCatalog()]);
    const byId = new Map(trails.map(t => [t.trail_id, t]));
    const original = favorites.map(saved => byId.get(saved.trail_id) || saved);
    const removed = new Set();
    const fields = bar(
      control("q", "Search saved trails", {type: "search"}),
      control("park", "Park", {choices: choices(original.map(t => t.park_name).filter(Boolean))}),
      control("difficulty", "Difficulty", {choices: choices(original.flatMap(t => asTokens(t.difficulty)))}),
      control("activity", "Activity", {choices: choices(original.flatMap(t => asTokens(t.activities)))}),
      control("max", "Maximum miles", {type: "number", min: ".1", step: ".1"}),
      control("sort", "Sort by", {choices: [["added", "Date added"], ["name", "Name"], ["distance", "Distance"], ["difficulty", "Difficulty"]]}),
    );
    const grid = el("div", null, {class: "social-grid"});
    const val = name => fields.querySelector("[name=" + name + "]").value;
    function update() {
      const q = val("q").trim().toLowerCase();
      const max = Number(val("max"));
      const matches = original.filter(t => !removed.has(t.trail_id) &&
        (!q || ((t.trail_name || "") + " " + (t.park_name || "")).toLowerCase().includes(q)) &&
        (!val("park") || t.park_name === val("park")) &&
        (!val("difficulty") || asTokens(t.difficulty).includes(val("difficulty"))) &&
        (!val("activity") || asTokens(t.activities).includes(val("activity"))) &&
        (!max || (t.length_miles != null && Number(t.length_miles) <= max)));
      const difficultyRank = trail => {
        const order = ["easiest", "easy", "moderate", "more difficult", "difficult", "most difficult", "very difficult"];
        const known = asTokens(trail.difficulty).map(value => order.indexOf(value.toLowerCase())).filter(rank => rank >= 0);
        return known.length ? Math.max(...known) : order.length;
      };
      const sorts = {
        name: (a, b) => (a.trail_name || "").localeCompare(b.trail_name || ""),
        distance: (a, b) => Number(a.length_miles ?? Infinity) - Number(b.length_miles ?? Infinity),
        difficulty: (a, b) => difficultyRank(a) - difficultyRank(b) || (a.trail_name || "").localeCompare(b.trail_name || ""),
      };
      if (sorts[val("sort")]) matches.sort(sorts[val("sort")]);
      grid.replaceChildren(...(matches.length ? matches.map(t => trailCard(t, true)) :
        [el("p", "No matching favorites. Save trails from Explore Trails.")]));
    }
    fields.addEventListener("input", update);
    document.addEventListener("favoriteschange", event => { removed.add(event.detail); update(); });
    outlet.replaceChildren(fields, grid);
    update();
  }

  async function recommendationsPage() {
    setTitle("Recommendations");
    outlet.replaceChildren(card(el("h2", "Trail planning tools"),
      link("Filter recommendations, compare trails or plan by available time", "/tools")));
    if (!user?.verified) {
      outlet.append(card(link("Sign in for personalized trail picks", "/community/account?next=/community/recommendations")));
      const result = await json("/api/advanced/recommend", "POST", {miles: 3});
      section(outlet, "Explore Ohio trails", result.results.map(t => trailCard(t)), undefined, true);
      return;
    }
    const results = el("div");
    async function load(coords) {
      const {sections} = await api("/recommendations", coords ? "POST" : "GET", coords);
      results.replaceChildren();
      for (const [name, trails] of Object.entries(sections)) {
        if (trails.length) section(results, name, trails.map(t => trailCard(t)), undefined, true);
      }
      if (coords && !sections["Trails Near You"]?.length) message("No recommended trails have location data.");
    }
    if (navigator.geolocation) outlet.append(button("Use my location", async () => {
      const position = await new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(resolve,
        () => reject(Error("Location is unavailable. You can set a preferred park in My Profile.")),
        {timeout: 12000, maximumAge: 300000}));
      const {latitude, longitude} = position.coords;
      await load({lat: Number(latitude.toFixed(2)), lon: Number(longitude.toFixed(2))});
    }));
    outlet.append(results);
    await load();
  }

  const eventDate = value => {
    const d = new Date(value);
    const wall = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
    return wall.toISOString().slice(0, 16);
  };

  function eventCard(e) {
    const heading = el("h3");
    heading.append(link(e.title, "/community/event/" + e.id));
    const content = card(heading,
      el("p", [timestamp(e.starts_at), e.park_name, e.trail_name].filter(Boolean).join(" · ")),
      el("p", [e.visibility === "friends" ? "Friends only" : "Public", "@" + e.username, e.state].join(" · "),
        {class: "social-muted"}));
    if (e.has_cover) content.prepend(el("img", null, {src: base + "/events/" + e.id + "/cover",
      class: "social-image", loading: "lazy", alt: ""}));
    if (e.details.description) content.append(el("p", e.details.description));
    return content;
  }

  async function feedPage(mine = false) {
    setTitle(mine ? "My Hikes" : "Hiking Feed");
    if (!userRequired()) return;
    const query = new URLSearchParams(search);
    if (mine) query.set("view", "mine");
    const {events} = await api("/events?" + query);
    outlet.replaceChildren();
    const toolbar = bar(link("Plan a hike", "/community/new-hike"));
    toolbar.firstChild.className = "social-button primary";
    if (!mine) {
      for (const [id, label] of [["for_you", "For You"], ["friends", "Friends"], ["public", "Public Hikes"],
        ["upcoming", "Upcoming Hikes"], ["mine", "My Hikes"], ["past", "Past Hikes"]]) {
        const item = button(label, async () => {
          search.set("view", id);
          search.set("page", "1");
          history.replaceState(null, "", location.pathname + "?" + search);
          await feedPage();
        });
        item.setAttribute("aria-pressed", String((search.get("view") || "for_you") === id));
        toolbar.append(item);
      }
    }
    outlet.append(toolbar, card(form([
      bar(control("from", "From date", {type: "date", value: search.get("from")}),
        control("location", "Park", {value: search.get("location")}),
        control("difficulty", "Difficulty", {value: search.get("difficulty")}),
        control("miles", "Maximum miles", {type: "number", min: ".1", step: ".1", max: 500, value: search.get("miles")})),
    ], "Apply filters", async payload => {
      for (const [key, value] of Object.entries(payload)) {
        if (value) search.set(key, value);
        else search.delete(key);
      }
      search.set("page", "1");
      history.replaceState(null, "", location.pathname + "?" + search);
      await feedPage(mine);
    })));
    const grid = el("div", null, {class: "social-grid"});
    grid.append(...(events.length ? events.map(eventCard) : [el("p", "No hikes match this view.")]));
    outlet.append(grid);
    paginator(outlet, events.length, () => feedPage(mine));
  }

  async function eventForm(existing) {
    const trails = await trailCatalog();
    const details = existing?.details || {};
    const selected = existing?.trail_id || search.get("trail") || "";
    const options = [["", "Select a trail"], ...trails.map(t => [t.trail_id,
      t.trail_name + " · " + (t.park_name || "Park unlisted")])];
    const trailInput = control("trail_id", "Trail", {required: "", choices: options, value: selected});
    const summary = el("p", "", {class: "social-muted", role: "status"});
    const setTrail = () => {
      const trail = trails.find(t => t.trail_id === Number(trailInput.lastChild.value));
      summary.textContent = trail ? [trail.park_name, trail.length_miles == null ? "" :
        Number(trail.length_miles).toFixed(2) + " mi", trail.difficulty].filter(Boolean).join(" · ") : "";
      return trail;
    };
    setTrail();
    const difficulty = control("difficulty", "Difficulty", {value: details.difficulty, maxlength: 50});
    trailInput.lastChild.addEventListener("change", () => {
      difficulty.lastChild.value = (setTrail()?.difficulty || "").slice(0, 50);
    });
    if (!existing) difficulty.lastChild.value = (setTrail()?.difficulty || "").slice(0, 50);
    return form([
      control("title", "Hike title", {required: "", maxlength: 150, value: existing?.title}),
      trailInput, summary,
      control("starts_at", "Date and time (your local time)", {type: "datetime-local", required: "",
        value: existing ? eventDate(existing.starts_at) : ""}),
      control("description", "Description", {type: "textarea", value: details.description, maxlength: 2000}),
      control("meeting_location", "Meeting point (shown to accepted participants only)", {value: details.meeting_location, maxlength: 250}),
      bar(control("duration", "Estimated duration", {value: details.duration, maxlength: 50}),
        control("pace", "Expected pace", {value: details.pace, maxlength: 50}), difficulty,
        control("capacity", "Guest limit (optional)", {type: "number", min: 1, max: 500, value: existing?.capacity})),
      control("instructions", "Instructions for accepted participants", {type: "textarea", value: details.instructions, maxlength: 1000}),
      control("visibility", "Who can see this hike?", {value: existing?.visibility || "friends",
        choices: [["friends", "Accepted friends only"], ["public", "All signed-in community members"]]}),
      control("approval", "Review requests before people join", {type: "checkbox", value: existing?.approval ?? true}),
    ], existing ? "Save changes" : "Publish hike", async payload => {
      payload.starts_at = new Date(payload.starts_at).toISOString();
      const response = await api(existing ? "/events/" + existing.id : "/events", existing ? "PUT" : "POST", payload);
      if (existing) {
        message(response.message);
        await eventPage(existing.id);
      } else location.href = "/community/event/" + response.id;
    });
  }

  async function newEventPage() {
    setTitle("Plan a hike");
    if (!userRequired()) return;
    outlet.replaceChildren(card(await eventForm()));
  }

  async function eventPage(id) {
    setTitle("Hike details");
    if (!userRequired()) return;
    const endpoint = "/events/" + id;
    const e = await api(endpoint + "?page=" + (search.get("page") || 1));
    setTitle(e.title);
    const isOwner = e.owner_id === user.id;
    const upcoming = new Date(e.starts_at) > new Date();
    const signup = upcoming && e.state === "open";
    const manageable = ["open", "closed"].includes(e.state);
    const action = (label, suffix, payload, method = "POST", confirmMessage) => button(label, async () => {
      if (confirmMessage && !confirm(confirmMessage)) return;
      const result = await api(endpoint + suffix, method, payload);
      message(result.message || (result.liked ? "Hike liked." : "Like removed."));
      await eventPage(id);
    });
    outlet.replaceChildren(eventCard(e));
    const info = card(el("h2", "Hike details"));
    for (const [key, label] of [["meeting_location", "Meeting point"], ["duration", "Duration"], ["pace", "Pace"],
      ["difficulty", "Difficulty"], ["instructions", "Instructions"]]) {
      const value = e.details[key] || (key === "difficulty" ? e.trail_difficulty : "");
      if (value) info.append(el("p", label + " · " + value));
    }
    info.append(link("Trail details", "/trail/" + e.trail_id));
    info.append(el("p", e.accepted_count + (e.capacity ? " of " + e.capacity : "") + " guest spots filled."));
    const actions = bar(action(e.liked ? "Unlike (" + e.likes + ")" : "Like (" + e.likes + ")", "/like", {liked: !e.liked}, "PUT"),
      reportButton("event", Number(id)));
    if (signup && !isOwner && !e.membership) actions.prepend(action(e.approval ? "Request to join" : "Join hike",
      "/participation", {action: "join"}));
    if (e.membership) {
      info.append(el("p", "Your participation · " + e.membership));
      if (e.state !== "completed") actions.append(action("Withdraw", "/participation", {action: "withdraw"}));
    }
    if (isOwner && manageable) {
      if (upcoming) actions.append(action(e.state === "open" ? "Close registration" : "Reopen registration", "/state",
        {state: e.state === "open" ? "closed" : "open"}));
      if (!upcoming) actions.append(action("Mark completed", "/state", {state: "completed"}));
      actions.append(action("Cancel hike", "/state", {state: "cancelled"}, "POST", "Cancel this hike and notify participants?"));
    }
    outlet.append(info, actions);
    if (isOwner) {
      if (manageable) {
        const manage = el("details");
        manage.append(el("summary", "Edit hike"), await eventForm(e));
        outlet.append(card(manage));
      }
      outlet.append(card(uploadForm(endpoint + "/cover", "Cover photo")));
    }
    if (signup) {
      const {friends} = await api("/friends");
      if (friends.length) outlet.append(card(form([
        control("user_id", "Invite a friend", {required: "", choices: [["", "Select a friend"],
          ...friends.map(f => [f.id, f.profile.display_name || "@" + f.username])]}),
      ], "Send invitation", async payload => message((await api(endpoint + "/invite", "POST", payload)).message))));
    }
    section(outlet, "Participants", e.participants.map(p => card(
      link("@" + p.username, "/community/person/" + p.id), el("p", p.status),
      ...(isOwner && manageable ? [bar(
        ...(p.status === "pending" ? [
          ...(upcoming ? [action("Accept", "/participation", {action: "accept", user_id: p.id})] : []),
          action("Decline", "/participation", {action: "decline", user_id: p.id}),
        ] : [action("Remove", "/participation", {action: "remove", user_id: p.id})]),
      )] : [])
    )), "No participants yet.", true);
    const comments = section(outlet, "Comments", e.comments.map(c => card(
      link("@" + c.username, "/community/person/" + c.user_id), el("p", c.body),
      el("p", timestamp(c.created_at), {class: "social-muted"}), reportButton("comment", c.id))), "No comments yet.");
    paginator(comments, e.comments.length, () => eventPage(id));
    if (e.state !== "cancelled") comments.append(form([
      control("body", "Add a comment", {type: "textarea", maxlength: 1500, required: ""}),
    ], "Post comment", async payload => {
      message((await api(endpoint + "/comment", "POST", payload)).message);
      await eventPage(id);
    }));
  }

  async function notificationPage() {
    setTitle("Notifications");
    if (!user) return userRequired();
    const {notifications} = await api("/notifications?" + search);
    async function mark(id) {
      await api("/notifications/read", "POST", {id});
      await refresh();
      await notificationPage();
    }
    outlet.replaceChildren(bar(button("Mark all as read", () => mark(null)),
      link("Notification preferences", "/community/privacy")));
    for (const n of notifications) outlet.append(card(el("p", n.message),
      el("p", timestamp(n.created_at) + (n.seen ? "" : " · Unread"), {class: "social-muted"}),
      ...(n.seen ? [] : [button("Mark as read", () => mark(n.id))])));
    if (!notifications.length) outlet.append(el("p", "You have no notifications on this page."));
    paginator(outlet, notifications.length, notificationPage);
  }

  function displayTable(parent, headers, rows) {
    const wrap = el("div", null, {class: "social-table"});
    const table = el("table");
    const head = table.createTHead().insertRow();
    for (const text of headers) head.append(el("th", text, {scope: "col"}));
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const value of row) {
        const cell = tr.insertCell();
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value ?? "";
      }
    }
    wrap.append(table);
    parent.append(wrap);
  }

  const adminSections = [["overview", "Overview"], ["users", "Users"], ["trails", "Trails"], ["events", "Public Hikes"],
    ["reports", "Reports"], ["settings", "Site Settings"], ["audit", "Audit Log"]];

  function adminButton(label, path, method, payload, confirmText) {
    return button(label, async () => {
      if (confirmText && !confirm(confirmText)) return;
      const body = typeof payload === "function" ? payload() : payload;
      if (!body) return;
      message((await api("/admin/" + path, method, body)).message);
      await adminPage();
    });
  }

  function trailEditor(parks, record = null) {
    return form([
      control("trail_name", "Trail name", {value: record?.trail_name, required: "", maxlength: 150}),
      control("park_id", "Park", {value: record?.park_id, required: "", choices: parks.map(p => [p.park_id, p.park_name])}),
      control("length_miles", "Length in miles", {type: "number", min: ".000001", step: ".000001", required: "",
        value: record?.length_miles}),
      control("image_url", "Image (HTTPS URL)", {type: "url", maxlength: 500, value: record?.image_url}),
      control("category", "Category", {value: record?.category, maxlength: 80}),
      control("archived", "Archive trail", {type: "checkbox", value: record?.archived}),
      control("featured", "Feature trail", {type: "checkbox", value: record?.featured}),
    ], record ? "Save trail" : "Add trail", async payload => {
      message((await api("/admin/trails" + (record ? "/" + record.trail_id : ""), record ? "PUT" : "POST", payload)).message);
      await adminPage();
    });
  }

  async function adminPage() {
    setTitle("Admin Dashboard");
    outlet.replaceChildren();
    if (!user) {
      outlet.append(card(el("h2", "Staff sign in"), loginForm(true)));
      return;
    }
    if (!user.verified || !["admin", "moderator"].includes(user.role)) {
      outlet.append(card(el("p", "This page requires an authorized staff account.")));
      return;
    }
    const full = user.role === "admin";
    const sectionName = search.get("section") || "overview";
    const navigation = bar(...adminSections.filter(([key]) => full || !["settings", "audit"].includes(key)).map(([key, label]) => {
      const tab = button(label, async () => {
        search.set("section", key);
        search.delete("page"); search.delete("q"); search.delete("status");
        history.replaceState(null, "", location.pathname + "?" + search);
        await adminPage();
      });
      tab.setAttribute("aria-pressed", String(sectionName === key));
      return tab;
    }));
    outlet.append(navigation);
    if (sectionName === "overview") {
      const {stats, popular} = await api("/admin");
      const labels = {users: "Registered users", active: "Active (30 days)", new_users: "New registrations (7 days)",
        suspended: "Suspended users", trails: "Available trails", favorites: "Trail saves", events: "Hikes",
        upcoming: "Upcoming hikes", completed: "Completed hikes", reports: "Unresolved reports"};
      section(outlet, "Overview", Object.entries(labels).map(([key, label]) =>
        card(el("h3", label), el("strong", stats[key]))), undefined, true);
      const popularSection = el("section");
      popularSection.append(el("h2", "Most saved trails"));
      displayTable(popularSection, ["Trail", "Saves"], popular.map(t => [t.trail_name, t.saves]));
      outlet.append(popularSection);
      return;
    }
    const {rows} = await api("/admin/" + sectionName + "?" + search);
    if (["users", "trails", "events"].includes(sectionName)) outlet.append(card(form([
      bar(control("q", "Search " + sectionName, {type: "search", value: search.get("q")}),
        ...(sectionName === "users" ? [control("status", "Account status", {value: search.get("status") || "all",
          choices: [["all", "Any"], ["active", "Active"], ["suspended", "Suspended"]]})] : [])),
    ], "Search", async payload => {
      for (const [key, value] of Object.entries(payload)) search.set(key, value);
      search.set("page", "1");
      history.replaceState(null, "", location.pathname + "?" + search);
      await adminPage();
    })));
    if (sectionName === "users") {
      displayTable(outlet, ["Username", "Role", "Status", "Actions"], rows.map(r => {
        const path = "users/" + r.id;
        const actions = bar();
        if (r.id !== user.id && r.role !== "admin" && (full || r.role === "member")) {
          actions.append(adminButton(r.suspended ? "Reactivate" : "Suspend", path, "POST",
            {action: r.suspended ? "reactivate" : "suspend"}),
          adminButton("Warn", path, "POST", () => {
            const message = prompt("Enter an account warning.");
            return message && {action: "warn", message};
          }));
          if (full) actions.append(adminButton("Assign role", path, "POST", () => {
            const role = prompt("Enter member, moderator or admin.");
            return role && {action: "role", role};
          }, "Change this user's access privileges?"), adminButton("Delete", path, "POST", {action: "delete"},
            "Permanently delete this account and its data?"));
        }
        const details = el("div", "@" + r.username);
        if (r.email) details.append(el("div", r.email, {class: "social-muted"}));
        return [details, r.role, r.suspended ? "Suspended" : r.verified ? "Verified" : "Unverified", actions];
      }));
    } else if (sectionName === "trails") {
      const {parks} = await json("/api/parks");
      if (full) {
        for (const [label, editor] of [["Add trail", trailEditor(parks)], ["Import trail dataset", form([
          control("trails", "JSON array of trails (up to 250)", {type: "textarea", required: ""}),
        ], "Import dataset", async payload => {
          let trails;
          try { trails = JSON.parse(payload.trails); } catch { throw Error("Paste a valid JSON array."); }
          message((await api("/admin/trails/import", "POST", {trails})).message);
          await adminPage();
        })]]) {
          const block = el("details");
          block.append(el("summary", label), editor);
          outlet.append(card(block));
        }
      }
      for (const r of rows) {
        const row = card(el("h3", r.trail_name), el("p", r.length_miles + " mi · " +
          (r.archived ? "Archived" : "Available") + (r.featured ? " · Featured" : "")));
        if (full) {
          const edit = el("details");
          edit.append(el("summary", "Edit trail"), trailEditor(parks, r));
          row.append(edit);
        }
        outlet.append(row);
      }
    } else if (sectionName === "events") {
      displayTable(outlet, ["Hike", "State", "Actions"], rows.map(r => [
        link(r.title, "/community/event/" + r.id), r.state,
        bar(adminButton(r.featured ? "Unfeature" : "Feature", "events/" + r.id, "POST",
          {action: r.featured ? "unfeature" : "feature"}),
        ...(r.state === "removed" ? [] : [adminButton("Remove", "events/" + r.id, "POST", {action: "remove"}, "Remove this public hike?")]))
      ]));
    } else if (sectionName === "reports") {
      for (const r of rows) {
        const details = el("div");
        const path = "reports/" + r.id;
        outlet.append(card(el("h3", r.kind + " report #" + r.id),
          el("p", r.reason), el("p", (r.resolved ? "Resolved" : "Open") + " · " + timestamp(r.created_at)),
          bar(button("Review reported content", async () => {
            const {subject} = await api("/admin/" + path);
            const text = subject?.body || subject?.details?.description || subject?.title || subject?.username || "Content unavailable.";
            details.replaceChildren(el("p", text));
          }), ...(r.resolved ? [] : [adminButton("Resolve", path, "POST", {action: "resolve"}),
            ...(r.kind === "user" ? [] : [adminButton("Remove content", path, "POST", {action: "remove"},
              "Remove the reported content?")])])), details));
      }
    } else if (sectionName === "settings") {
      const settings = new Map(rows.map(r => [r.name, r.value]));
      for (const [key, label, max] of [["announcement", "Homepage announcement", 255],
        ["guidelines", "Community guidelines", 5000], ["site_title", "Site title", 80],
        ["recommendation_boost", "Favorite similarity weight (0–3)", 5]]) {
        outlet.append(card(form([control("value", label, {type: max > 80 ? "textarea" : "text",
          value: settings.get(key) || (key === "recommendation_boost" ? "1" : ""), maxlength: max}),
        ...(key === "announcement" ? [control("broadcast", "Also notify community members", {type: "checkbox"})] : [])],
        "Save setting", async payload => message((await api("/admin/settings/" + key, "PUT", payload)).message))));
      }
    } else if (sectionName === "audit") {
      displayTable(outlet, ["Time", "Actor", "Action", "Target"], rows.map(r => [timestamp(r.created_at), r.actor, r.action, r.target]));
    }
    if (!rows.length && sectionName !== "settings") outlet.append(el("p", "No records on this page."));
    paginator(outlet, rows.length, adminPage);
  }

  async function render() {
    const [page, id] = route;
    switch (page) {
      case "account": return accountPage();
      case "profile": return profilePage();
      case "privacy": return profilePage(true);
      case "friends": return friendsPage();
      case "favorites": return favoritesPage();
      case "recommendations": return recommendationsPage();
      case "feed": return feedPage();
      case "my-hikes": return feedPage(true);
      case "new-hike": return newEventPage();
      case "event": return eventPage(id);
      case "notifications": return notificationPage();
      case "admin": return adminPage();
      case "person": {
        setTitle("Hiker profile");
        if (!userRequired()) return;
        const profile = await api("/profiles/" + id);
        setTitle(profile.profile.display_name || "@" + profile.username);
        outlet.replaceChildren();
        return appendProfile(outlet, profile, profile.id === user.id);
      }
      case "guidelines": {
        setTitle("Community guidelines");
        const {settings} = await api("/site");
        outlet.replaceChildren(card(el("p", settings.guidelines ||
          "Treat other hikers with respect. Share meeting details only with people who need them. Use Report to flag inappropriate content.")));
        return;
      }
      default:
        setTitle("Page unavailable");
        outlet.replaceChildren(link("Return to TouchGrass Ohio", "/"));
    }
  }

  sessionInfo().then(info => {
    user = info.user;
    return render();
  }).catch(error => {
    if (outlet.textContent.trim() === "Loading…") outlet.replaceChildren();
    reportError(error);
  });
})();
