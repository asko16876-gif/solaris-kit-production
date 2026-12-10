/*
 * Solaris shared scripts (owner: Architect).
 *
 * data-confirm="Question?" on a button, a link or a form asks the user to
 * confirm before the action is executed. Use it for every dangerous operation
 * (delete, cancel an order, mark a batch as defective ...).
 */
(function () {
  "use strict";

  document.addEventListener("click", function (event) {
    var element = event.target.closest("a[data-confirm], button[data-confirm]");
    if (!element) {
      return;
    }
    if (!window.confirm(element.getAttribute("data-confirm"))) {
      event.preventDefault();
      event.stopPropagation();
    }
  });

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (form.matches && form.matches("form[data-confirm]")) {
      if (!window.confirm(form.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    }
  });

  // Success and info messages fade away by themselves; warnings and errors stay.
  window.setTimeout(function () {
    document
      .querySelectorAll(".solaris-messages .alert-success, .solaris-messages .alert-info")
      .forEach(function (alert) {
        if (window.bootstrap && window.bootstrap.Alert) {
          window.bootstrap.Alert.getOrCreateInstance(alert).close();
        }
      });
  }, 6000);
})();
