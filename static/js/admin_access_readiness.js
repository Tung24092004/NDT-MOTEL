(function () {
    "use strict";
    var role = document.getElementById("chu_the");
    var person = document.getElementById("nguoi_id");
    if (!role || !person) return;
    function sync(clear) {
        if (clear) person.value = "";
        person.querySelectorAll("optgroup[data-role]").forEach(function (group) {
            var inactive = group.dataset.role !== role.value;
            group.hidden = inactive;
            group.disabled = inactive;
        });
    }
    role.addEventListener("change", function () { sync(true); });
    sync(false);
}());
