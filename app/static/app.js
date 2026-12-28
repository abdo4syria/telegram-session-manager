function connect() {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${window.location.host}/ws`);

  socket.onopen = () => socket.send("ping");

  socket.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "code") {
      const orderRow = document.querySelector(`tr[data-order="${payload.order_id}"]`);
      if (orderRow) {
        orderRow.querySelector(".code").textContent = payload.code;
        if (payload.twofa) {
          orderRow.querySelector(".twofa").textContent = payload.twofa;
        }
      }
      const accountRow = document.querySelector(`tr[data-slot="${payload.slot}"]`);
      if (accountRow) {
        accountRow.querySelector(".code").textContent = payload.code;
      }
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
    if (action === "remove-twofa") {
      if (!confirm("هل أنت متأكد من إزالة كلمة سر التحقق بخطوتين لهذا الحساب؟")) return;
      await fetch(`/admin/accounts/${id}/remove-twofa`, { method: "POST" });
      window.location.reload();
    }
    if (action === "clear-database") {
      if (!confirm("هل أنت متأكد من تفريغ قاعدة البيانات بالكامل؟ هذا الإجراء لا يمكن التراجع عنه وسيحذف جميع الحسابات، الطلبات، المنتجات، المستخدمين، وسجلات التدقيق.")) return;
      await fetch("/admin/database/clear", { method: "POST" });
      window.location.reload();
    }
  });
});

connect();