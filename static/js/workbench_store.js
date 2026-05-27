/**
 * 定制基因集基因篮（LocalStorage）。条目：{ id, gene_id, gene_name, species }
 */
(function (global) {
    var KEY = "ubox_workbench_v1";
    var MAX = 500;

    function read() {
        try {
            var raw = localStorage.getItem(KEY);
            var arr = raw ? JSON.parse(raw) : [];
            return Array.isArray(arr) ? arr : [];
        } catch (e) {
            return [];
        }
    }

    function write(arr) {
        localStorage.setItem(KEY, JSON.stringify(arr.slice(0, MAX)));
        syncNavBadge();
        try {
            global.dispatchEvent(new CustomEvent("ubox-workbench-changed", { detail: { count: arr.length } }));
        } catch (e) {}
    }

    function syncNavBadge() {
        var el = document.getElementById("wb-nav-count");
        var wrap = document.getElementById("wb-nav-count-wrap");
        if (!el) return;
        var n = read().length;
        if (n > 0) {
            el.textContent = String(n);
            el.hidden = false;
            if (wrap) wrap.hidden = false;
        } else {
            el.textContent = "";
            el.hidden = true;
            if (wrap) wrap.hidden = false;
        }
    }

    global.UboxWorkbench = {
        key: KEY,
        list: read,
        count: function () {
            return read().length;
        },
        add: function (item) {
            if (!item || item.id == null || !item.gene_id) return read();
            var arr = read();
            var id = Number(item.id);
            var gid = String(item.gene_id).trim();
            if (!gid) return arr;
            var ix = arr.findIndex(function (x) {
                return Number(x.id) === id;
            });
            var row = {
                id: id,
                gene_id: gid,
                gene_name: item.gene_name || "",
                species: item.species || "",
            };
            if (ix >= 0) arr[ix] = row;
            else arr.push(row);
            write(arr);
            return arr;
        },
        addMany: function (items) {
            var arr = read();
            (items || []).forEach(function (it) {
                if (!it || it.id == null || !it.gene_id) return;
                var id = Number(it.id);
                var gid = String(it.gene_id).trim();
                if (!gid) return;
                var ix = arr.findIndex(function (x) {
                    return Number(x.id) === id;
                });
                var row = {
                    id: id,
                    gene_id: gid,
                    gene_name: it.gene_name || "",
                    species: it.species || "",
                };
                if (ix >= 0) arr[ix] = row;
                else arr.push(row);
            });
            write(arr.slice(-MAX));
            return read();
        },
        remove: function (id) {
            id = Number(id);
            var arr = read().filter(function (x) {
                return Number(x.id) !== id;
            });
            write(arr);
            return arr;
        },
        clear: function () {
            write([]);
            return [];
        },
        syncNavBadge: syncNavBadge,
    };

    document.addEventListener("DOMContentLoaded", syncNavBadge);
})(typeof window !== "undefined" ? window : this);
