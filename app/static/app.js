const liveCodes = document.getElementById("live-codes");

function connect() {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${window.location.host}/ws`);

  socket.onopen = () => socket.send("ping");

  socket.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "code") {
      const item = document.createElement("li");
      item.textContent = `وحدة #${payload.slot} — الكود: ${payload.code}`;
      liveCodes.prepend(item);
    }
    if (payload.type === "order") {
      const row = document.querySelector(`tr[data-order="${payload.order_id}"]`);
      if (row) {
        row.querySelector(".status").textContent = payload.status;
        if (payload.code) {
          row.querySelector(".code").textContent = payload.code;
        }
      }
    }
  };

  socket.onclose = () => setTimeout(connect, 5000);
}

document.querySelectorAll("button[data-action]").forEach((button) => {
  button.addEventListener("click", async () => {
    const action = button.dataset.action;
    const id = button.dataset.id;
    if (action === "check") {
      await fetch(`/admin/accounts/${id}/check`, { method: "POST" });
      window.location.reload();
    }
    if (action === "release") {
      await fetch(`/admin/accounts/${id}/release`, { method: "POST" });
      window.location.reload();
    }
  });
});

connect();
