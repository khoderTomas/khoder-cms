<?php
/** Směrovač pro php -S ve zkoušce prodeje: adresy bez .html jako na serveru, zbytek jde rovnou ze složky. */
$path = rawurldecode((string) parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH));
$root = $_SERVER['DOCUMENT_ROOT'];
if ($path === '/') {
    $path = '/index';
}
if (str_contains($path, '..')) {
    http_response_code(400);
    return true;
}
if (str_ends_with($path, '.php') && is_file($root . $path)) {
    require $root . $path;
    return true;
}
if (is_file($root . $path)) {
    return false;
}
header('Content-Type: text/html; charset=utf-8');
if (!is_file("$root$path.html")) {
    http_response_code(404);
    $path = '/404';
}
readfile("$root$path.html");
return true;
