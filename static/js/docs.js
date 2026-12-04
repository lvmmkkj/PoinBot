document.addEventListener("DOMContentLoaded", function() {
  const content = document.getElementById("markdown-content");
  const tocList = document.getElementById("toc-list");
  
  if (content && tocList) {
    // Pega os H2 e H3 do conteúdo
    const headers = content.querySelectorAll("h2, h3");
    
    headers.forEach((header, index) => {
      if (!header.id) {
        header.id = "toc-" + index;
      }
      
      // Remove a barra (/) do nome do comando
      const tituloLimpo = header.textContent.replace("/", "").trim();
      const link = document.createElement("a");
      link.href = "#" + header.id;
      link.textContent = tituloLimpo;
      
      // Se for H3 (comando), adiciona um recuo na lista
      if (header.tagName.toLowerCase() === "h3") {
        link.className = "toc-link toc-h3";
      } else {
        link.className = "toc-link toc-h2";
      }
      
      tocList.appendChild(link);
    });

    // Se a página não tiver títulos (ex: Início), esconde a barra da direita
    if (headers.length === 0) {
      document.querySelector(".docs-sidebar-right").style.display = "none";
      document.querySelector(".docs-layout").style.gridTemplateColumns = "280px 1fr";
    }
  }
});