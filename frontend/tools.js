(() => {
  const {element: el, favoriteButton, link, json} = TouchGrass;
  const byId = id => document.getElementById(id);
  const value = id => byId(id).value;

  function setOptions(id, items, any = false) {
    const select = byId(id);
    select.replaceChildren();
    if (any) select.add(new Option("Any", ""));
    for (const [key, name] of items) select.add(new Option(name, key));
  }

  function table(target, rows, additional = []) {
    const columns = [
      ["trail_name", "Trail"], ["park_name", "Park"], ["length_miles", "Miles"], ["activities", "Activities"],
      ["difficulty", "Difficulty"], ["accessibility", "Accessibility"], ["status", "Status"], ...additional,
    ];
    if (!rows.length) {
      target.append(el("p", "No matching trails."));
      return;
    }
    const table = el("table");
    const heading = table.createTHead().insertRow();
    for (const [, label] of columns) heading.append(el("th", label, {scope: "col"}));
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const [key] of columns) {
        const cell = tr.insertCell();
        if (key === "trail_name") cell.append(link(row[key] || "Trail", "/trail/" + row.trail_id), favoriteButton(row.trail_id));
        else cell.textContent = row[key] ?? "Not available";
      }
    }
    target.append(table);
  }

  function post(mode, payload) {
    return json("/api/advanced/" + mode, "POST", payload);
  }

  function bind(id, output, action) {
    const button = byId(id);
    button.onclick = async () => {
      const target = byId(output);
      target.textContent = "Loading…";
      button.disabled = true;
      try {
        await action(target);
      } catch (error) {
        target.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  }

  bind("recommend", "recOut", async target => {
    const {results} = await post("recommend", {
      activity: value("activity"), difficulty: value("difficulty"), miles: value("miles"),
      accessible: byId("accessible").checked,
    });
    target.replaceChildren();
    table(target, results, [["score", "Score / 100"], ["reason", "Explanation"]]);
  });

  bind("compare", "compareOut", async target => {
    const response = await post("compare", {ids: [value("first"), value("second")]});
    target.replaceChildren();
    table(target, response.selected);
    target.append(el("h3", "Similar to first trail"));
    table(target, response.similar, [["score", "Similarity / 100"]]);
  });

  bind("plan", "planOut", async target => {
    const {results} = await post("plan", {
      activity: value("planActivity"), minutes: value("minutes"), speed: value("speed"), buffer: value("buffer"),
    });
    target.replaceChildren();
    table(target, results, [["estimated_minutes", "Estimated minutes"], ["remaining_minutes", "Remaining minutes"]]);
  });

  async function initialize() {
    const {trails} = await json("/api/trails");
    const collect = key => [...new Set(trails.flatMap(trail => String(trail[key] || "").split(",")
      .map(token => token.trim()).filter(Boolean)))].sort().map(value => [value, value]);
    setOptions("activity", collect("activities"), true);
    setOptions("planActivity", collect("activities"));
    setOptions("difficulty", collect("difficulty"), true);
    const options = trails.map(t => [t.trail_id, t.trail_name + " (" + (t.park_name || "Unknown park") + ")"]);
    setOptions("first", options);
    setOptions("second", options);
    if (options.length > 1) byId("second").selectedIndex = 1;
  }

  initialize().catch(error => { byId("recOut").textContent = error.message; });
})();
