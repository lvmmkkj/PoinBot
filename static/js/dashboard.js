document.addEventListener("DOMContentLoaded", function() {
  // 1. Lógica das Abas (Tabs)
  const tabs = document.querySelectorAll(".dash-tab");
  const panes = document.querySelectorAll(".dash-pane");

  if (tabs.length > 0) {
    tabs.forEach(tab => {
      tab.addEventListener("click", function(e) {
        e.preventDefault();
        tabs.forEach(t => t.classList.remove("active"));
        panes.forEach(p => p.style.display = "none");
        this.classList.add("active");
        const targetId = this.getAttribute("data-target");
        const targetPane = document.getElementById(targetId);
        if (targetPane) targetPane.style.display = "block";
      });
    });
  }
});