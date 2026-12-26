<?php

declare(strict_types=1);

/**
 * Writes tests/fixtures/php-reference.json by RUNNING particle-academy/fancy-git-bitbucket.
 *
 *     php scripts/generate_fixtures.php ../fancy-git-bitbucket-php
 *
 * Every row is a call, the responses a fake Bitbucket gives, and what the PHP
 * adapter sent and returned (or threw). Nothing here is computed by the Python
 * port. The response bodies start from the PHP and Node packages' own test
 * fixtures (ContractTest.php, contract.test.ts) and vary one field at a time.
 *
 * Every token here is fake.
 */

use FancyGit\Bitbucket\BitbucketProvider;
use FancyGit\Error\GitException;
use GuzzleHttp\Client;
use GuzzleHttp\Exception\ConnectException;
use GuzzleHttp\Handler\MockHandler;
use GuzzleHttp\HandlerStack;
use GuzzleHttp\Middleware;
use GuzzleHttp\Psr7\Request;
use GuzzleHttp\Psr7\Response;

$source = $argv[1] ?? null;
if ($source === null || ! is_file("$source/vendor/autoload.php")) {
    fwrite(STDERR, "usage: php scripts/generate_fixtures.php <fancy-git-bitbucket-php checkout with vendor/>\n");
    exit(2);
}
require "$source/vendor/autoload.php";
error_reporting(E_ALL & ~E_WARNING & ~E_DEPRECATED);

const TOKEN = 'bb-fake-token-0001';
const REF = ['provider' => 'bitbucket', 'owner' => 'team', 'name' => 'app'];
// ContractTest.php's BB_REPO.
const REPO = ['uuid' => '{42}', 'links' => ['html' => ['href' => 'https://bitbucket.org/team/app']], 'mainbranch' => ['name' => 'main'], 'is_private' => true, 'description' => ''];
// ContractTest.php's pull request, with the fields getReview reads.
const PR = ['id' => 1, 'title' => 'PR', 'state' => 'OPEN', 'links' => ['html' => ['href' => 'https://bitbucket.org/team/app/pull-requests/1']], 'source' => ['branch' => ['name' => 'f']], 'destination' => ['branch' => ['name' => 'main']], 'author' => ['display_name' => 'Ada'], 'description' => 'Body', 'created_on' => '2026-01-01T00:00:00+00:00', 'updated_on' => '2026-01-02T00:00:00+00:00'];
const COMMIT = ['hash' => '0123456789abcdef0123456789abcdef01234567', 'parents' => [['hash' => 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa']], 'author' => ['raw' => 'Ada <ada@example.com>'], 'date' => '2026-01-01T00:00:00+00:00', 'message' => "Subject\n\nBody"];
const STATUS = ['key' => 'ci', 'name' => 'CI', 'state' => 'SUCCESSFUL', 'url' => 'https://ci.example.com/1', 'created_on' => '2026-01-01T00:00:00+00:00', 'updated_on' => '2026-01-01T00:01:00+00:00'];

/** A response the fake gives: [status, body, headers] or ['connect' => message]. */
function json(mixed $body, int $status = 200): array
{
    return ['status' => $status, 'body' => json_encode($body, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), 'headers' => ['Content-Type' => 'application/json']];
}

function raw(int $status, string $body, array $headers = []): array
{
    return ['status' => $status, 'body' => $body, 'headers' => $headers];
}

/** @return array<string, mixed> */
function run(array $case): array
{
    $history = [];
    $queue = array_map(static fn (array $r) => isset($r['connect'])
        ? new ConnectException($r['connect'], new Request('GET', 'https://api.bitbucket.org/2.0'))
        : new Response($r['status'], $r['headers'], $r['body']), $case['responses']);
    $stack = HandlerStack::create(new MockHandler($queue));
    $stack->push(Middleware::history($history));
    $provider = new BitbucketProvider(new Client(['handler' => $stack]), $case['token'] ?? TOKEN, $case['baseUrl'] ?? 'https://api.bitbucket.org/2.0');

    $row = $case;
    foreach ($row['responses'] as $i => $r) {
        if (! isset($r['connect'])) {
            $row['responses'][$i]['reason'] = (new Response($r['status']))->getReasonPhrase();
        }
    }
    try {
        $row['result'] = $provider->{$case['call']}(...$case['args']);
        if ($row['result'] === null) {
            $row['result'] = null;
        }
    } catch (GitException $e) {
        $row['error'] = ['class' => 'GitException', 'code' => $e->errorCode->value, 'message' => $e->getMessage(), 'exitCode' => $e->getCode()];
    } catch (Throwable $e) {
        $row['error'] = ['class' => get_class($e), 'message' => $e->getMessage()];
    }
    $row['requests'] = array_map(static function (array $entry): array {
        $request = $entry['request'];
        $headers = [];
        foreach (['Accept', 'Authorization', 'Content-Type'] as $name) {
            if ($request->hasHeader($name)) {
                $headers[$name] = $request->getHeaderLine($name);
            }
        }
        $body = (string) $request->getBody();

        return ['method' => $request->getMethod(), 'url' => (string) $request->getUri(), 'headers' => $headers, 'json' => $body === '' ? null : json_decode($body, true)];
    }, $history);

    return $row;
}

$cases = [];
$add = static function (string $call, array $args, array $responses, array $extra = []) use (&$cases): void {
    $cases[] = ['call' => $call, 'args' => $args, 'responses' => $responses] + $extra;
};

// identify: the remote forms and the hosts.
$urls = [
    'git@bitbucket.org:acme/app.git', 'git@bitbucket.org:acme/app', 'https://bitbucket.org/acme/app.git', 'https://bitbucket.org/acme/app',
    'http://bitbucket.org/acme/app.git', 'ssh://git@bitbucket.org/acme/app.git', 'ssh://git@bitbucket.org:acme/app.git',
    'https://user@bitbucket.org/acme/app.git', 'https://stash.acme.test/scm/acme/app.git', 'git@github.com:acme/app.git',
    'git@BITBUCKET.ORG:acme/app.git', 'git@bitbucket.org:acme/app.git/', 'git@bitbucket.org:acme/app/extra.git', 'git@bitbucket.org:acme',
    "git@bitbucket.org:acme/app.git\n", "git@bitbucket.org:acme/app\n", 'git@bitbucket.org:acme/app.git.git', 'git@bitbucket.org:acme/.git',
    'git@bitbucket.org:../app.git', 'git@bitbucket.org:acme/..', 'git@bitbucket.org:acme/a b.git', 'git@bitbucket.org:acme/ü.git',
    'https://bitbucket.org:443/acme/app.git', 'git@bitbucket.org:0/0', 'git@bitbucket.org:acme/app.GIT', 'ftp://bitbucket.org/acme/app',
    '', 'bitbucket.org:acme/app', 'git@bitbucket.org:/acme/app', "git@bitbucket.org:acme/app\r",
];
foreach ($urls as $url) {
    $add('identify', [['name' => 'origin', 'fetchUrl' => $url]], []);
}

// repository: the fixture, then one field at a time.
$add('repository', [REF], [json(REPO)]);
foreach (['description' => ['A repo', '', '0', null, '00', ' '], 'mainbranch' => [null, ['name' => 'develop'], ['name' => null], []], 'is_private' => [false, true]] as $field => $values) {
    foreach ($values as $value) {
        $add('repository', [REF], [json([$field => $value] + REPO)]);
    }
}
$missing = REPO;
unset($missing['mainbranch'], $missing['description']);
$add('repository', [REF], [json($missing + ['description' => null])]);
foreach ([['team', 'app'], ['a b', 'c/d'], ['ü', 'ß'], ['a%2F', 'x#y'], ['a?b', 'c&d'], ['~u', 'n.m'], ['0', '0'], ['{uuid}', 'r+s']] as [$owner, $name]) {
    $add('repository', [['provider' => 'bitbucket', 'owner' => $owner, 'name' => $name]], [json(REPO)]);
}
foreach (['https://api.bitbucket.org/2.0/', 'https://api.bitbucket.org/2.0///', 'https://bb.example.test/2.0'] as $base) {
    $add('repository', [REF], [json(REPO)], ['baseUrl' => $base]);
}

// listReviews: state, cursor and limit, and the `next` URL forms.
foreach ([[], ['state' => 'open'], ['state' => 'merged'], ['state' => 'closed'], ['state' => 'all'], ['state' => 'OPEN'], ['limit' => 1], ['limit' => 100], ['cursor' => '2'], ['cursor' => '2', 'limit' => 5], ['cursor' => 'a b'], ['cursor' => 'x&y=z'], ['cursor' => '~ü'], ['cursor' => '']] as $query) {
    $add('listReviews', [REF, $query], [json(['values' => [PR], 'size' => 1])]);
}
foreach ([null, 0, -5, 1, 9, 10, 11, 49, 50, 51, 99, 100, 101, 5000, 7.9, 0.5, '20', '-3', '500', '99999999999999999999', 'abc', '7x', '', ' 7', '7.5', "7\n", '30&state=MERGED', true, false, [5], []] as $limit) {
    $add('listReviews', [REF, ['limit' => $limit]], [json(['values' => [PR], 'size' => 1])]);
}
foreach ([['state' => null], ['state' => ''], ['state' => 'draft'], ['state' => 'open', 'cursor' => '2', 'limit' => 20], ['state' => null, 'cursor' => '3']] as $query) {
    $add('listReviews', [REF, $query], [json(['values' => [PR], 'size' => 1])]);
}
$nexts = [
    'https://api.bitbucket.org/2.0/repositories/team/app/pullrequests?state=OPEN&page=2&pagelen=1', 'https://api.bitbucket.org/2.0/x?page=3',
    'https://api.bitbucket.org/2.0/x?pagelen=1', 'https://api.bitbucket.org/2.0/x?page=', 'https://api.bitbucket.org/2.0/x?page=a+b', 'https://api.bitbucket.org/2.0/x?page=a%20b',
    'https://api.bitbucket.org/2.0/x?page=1&page=2', 'https://api.bitbucket.org/2.0/x?page[]=2', 'https://api.bitbucket.org/2.0/x?page=2#frag', 'https://api.bitbucket.org/2.0/x',
    '', 'not a url', '?page=7', 'https://api.bitbucket.org/2.0/x?PAGE=2', 'https://api.bitbucket.org/2.0/x?page=%C3%BC', 'https://api.bitbucket.org/2.0/x?a=1&page=9&b=2',
];
foreach ($nexts as $next) {
    $add('listReviews', [REF, []], [json(['values' => [PR], 'size' => 9, 'next' => $next])]);
}
$add('listReviews', [REF, []], [json(['values' => [PR], 'next' => null])]);
$add('listReviews', [REF, []], [json(['values' => []])]);
$add('listReviews', [REF, []], [json(['values' => [PR, ['id' => 2, 'state' => 'MERGED'] + PR, ['id' => 3, 'state' => 'DECLINED'] + PR, ['id' => 4, 'state' => 'SUPERSEDED'] + PR], 'size' => 4])]);
$noAuthor = PR;
unset($noAuthor['author']);
$add('listReviews', [REF, []], [json(['values' => [$noAuthor, ['author' => ['display_name' => null]] + PR, ['author' => []] + PR], 'size' => 3])]);

// getReview.
$add('getReview', [REF, 1], [json(PR)]);
foreach (['', '0', null, "Line\nTwo"] as $body) {
    $add('getReview', [REF, 7], [json(['description' => $body, 'id' => 7] + PR)]);
}

// createReview.
$add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [json(PR, 201)]);
$add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'body' => 'B']], [json(PR, 201)]);
$add('createReview', [REF, ['title' => 'ü "q" /', 'sourceBranch' => 'feat/x', 'targetBranch' => 'main', 'body' => null, 'draft' => true]], [json(PR, 201)]);

// Drafts: only a true `draft` is sent, and only an open pull request reads as one.
foreach ([true, false, null, 'true', 'false', 1, 0, []] as $draft) {
    $add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => $draft]], [json(['draft' => $draft] + PR, 201)]);
    $add('getReview', [REF, 1], [json(['draft' => $draft] + PR)]);
}
$add('listReviews', [REF, []], [json(['values' => array_map(static fn (string $state) => ['state' => $state, 'draft' => true] + PR, ['OPEN', 'MERGED', 'DECLINED', 'SUPERSEDED', 'open']), 'size' => 5])]);

// compare.
$add('compare', [REF, 'main', 'feature'], [json(['values' => [COMMIT]])]);
$add('compare', [REF, 'main', 'feat/x y'], [json(['values' => []])]);
$add('compare', [REF, 'a/b', 'c#d?e'], [json(['values' => [COMMIT, ['hash' => 'abc', 'parents' => []] + COMMIT]])]);
foreach (["\n\nLeading", "", "\n", "One line", "a\r\nb", "  x\ny"] as $message) {
    $add('compare', [REF, 'main', 'feature'], [json(['values' => [['message' => $message] + COMMIT]])]);
}
$add('compare', [REF, 'main', 'feature'], [json(['values' => [['author' => []] + COMMIT, ['author' => ['raw' => null]] + COMMIT]])]);
$add('compare', [REF, 'main', 'feature'], [json(['values' => [['parents' => [['hash' => 'p1'], ['type' => 'commit'], ['hash' => 'p2']]] + COMMIT]])]);

// checks.
$add('checks', [REF, 'abc123'], [json(['values' => [STATUS]])]);
$add('checks', [REF, 'feat/x'], [json(['values' => []])]);
foreach (['SUCCESSFUL', 'INPROGRESS', 'STOPPED', 'FAILED', 'OTHER'] as $state) {
    $add('checks', [REF, 'abc'], [json(['values' => [['state' => $state] + STATUS]])]);
}
foreach (['', '0', null] as $name) {
    $add('checks', [REF, 'abc'], [json(['values' => [['name' => $name] + STATUS]])]);
}
$add('checks', [REF, 'abc'], [json(['values' => [['key' => 'k', 'name' => 'N', 'state' => 'FAILED']]])]);

// Owners, names and refs that are not one plain segment, or not a ref git allows.
foreach (['', '.', '..', 'a/b', 'a\\b', 'a b', "a\nb", "a\x7F", 'a..b', '...', '.a'] as $value) {
    $add('repository', [['owner' => $value] + REF], [json(REPO)]);
    $add('repository', [['name' => $value] + REF], [json(REPO)]);
}
foreach (['', '.', '..', '../x', 'a/./b', 'a/..', ' ', "main\n", "a\x7F", 'a..b', '.a', 'a//b', '/a', 'a/'] as $value) {
    foreach ([[$value, 'main'], ['main', $value], [$value, '..']] as [$from, $to]) {
        $add('compare', [REF, $from, $to], [json(['values' => []])]);
    }
    $add('checks', [REF, $value], [json(['values' => []])]);
}
$add('compare', [['owner' => '..'] + REF, '..', 'main'], [json(['values' => []])]);

// Failures: the status table, the bodies, the retries.
foreach ([400, 401, 403, 404, 405, 409, 410, 418, 422, 429, 451, 499] as $status) {
    $add('repository', [REF], [json(['type' => 'error', 'error' => ['message' => 'Nope here']], $status)]);
}
foreach ([500, 502, 503, 504, 599] as $status) {
    $add('repository', [REF], [json([], $status), json(REPO)]);
    $add('repository', [REF], [json([], $status), json([], $status), json([], $status), json(REPO)]);
    $add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [json([], $status), json(PR, 201)]);
}
$add('repository', [REF], [json([], 500), json(['type' => 'error', 'error' => ['message' => 'gone']], 404)]);
$bodies = [
    json(['message' => 'top-level']), json(['error' => ['message' => 'nested'], 'message' => 'top']), json(['error' => 'flat']), json(['error' => ['message' => 5]]),
    json(['message' => ['x']]), json([]), raw(404, 'not json'), raw(404, ''), json(['error' => ['message' => "line\none\ttab\x01\x7f end"]]),
    json(['error' => ['message' => str_repeat('a', 499)]]), json(['error' => ['message' => str_repeat('a', 500)]]), json(['error' => ['message' => str_repeat('a', 501)]]),
    json(['error' => ['message' => str_repeat('a', 498).'üü']]), json(['error' => ['message' => str_repeat('ü', 300)]]), json(['error' => ['message' => str_repeat('a', 499).'€x']]), json(['error' => ['message' => str_repeat('a', 498).'€x']]),
    json(['error' => ['message' => 'Authorization: Bearer abcdef0123456789abcdef']]), json(['error' => ['message' => 'echo '.TOKEN]]),
    json(['error' => ['message' => "\r\n"]]), json(['error' => ['message' => '']]), json(['message' => '']),
];
foreach ($bodies as $body) {
    $body['status'] = 404;
    $add('repository', [REF], [$body]);
}
$add('repository', [REF], [raw(404, json_encode(['error' => ['message' => 'x']]), [])]);
$add('repository', [REF], [['connect' => 'cURL error 7: Failed to connect']]);
$add('repository', [REF], [['connect' => 'cURL error 28: timed out']]);
$add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [['connect' => 'reset']]);
$add('repository', [REF], [raw(200, 'not json')]);
$add('repository', [REF], [raw(200, '')]);

$rows = array_map('run', $cases);

$baseUrls = [];
foreach ([
    'https://git.example.com', 'https://git.example.com/', 'https://git.example.com//', 'https://git.example.com/api/v3', 'https://git.example.com/api/v3//', 'HTTPS://GIT.example.COM/API/v3',
    'https://git.example.com:443', 'https://git.example.com:8443/2.0', 'https://git.example.com:0', 'https://git.example.com:99999', 'https://git.example.com:abc', 'https://git.example.com:',
    'http://git.example.com', 'HTTP://git.example.com', 'http://u:p@git.example.com', 'ftp://git.example.com', 'file:///etc/passwd', 'git.example.com', '//git.example.com', 'https:git.example.com', 'https://', 'https:///x', '://x',
    'https://u:p@git.example.com', 'https://u@git.example.com', 'https://git.example.com/a@b', 'https://git.example.com?x=1', 'https://git.example.com#x', 'https://git.example.com/?',
    'https://git.example.com\\@evil.example', "https://git.example.com\n", "https://git.example.com\t", "https://git.example.com/\x00", "https://git.example.com/\x7F", ' https://git.example.com', 'https://git.example.com /x', '', ' ',
    'https://git.example.com/a//b', 'https://git.example.com/../x', 'https://git.example.com/./x', 'https://git.example.com/...', 'https://git.example.com/%2e%2e', 'https://git.example.com/ü', 'https://git.example.com/~u/a.b-c_d',
    'https://[::1]', 'https://[::1]:8443/x', 'https://[zz]', 'https://[]', 'https://127.0.0.1', 'https://-bad.example', 'https://bad-.example', 'https://a..b', 'https://a_b.example', 'https://ü.example',
] as $url) {
    try {
        $baseUrls[] = ['url' => $url, 'result' => BitbucketProvider::normalizeBaseUrl($url)];
    } catch (GitException $e) {
        $baseUrls[] = ['url' => $url, 'refused' => $e->errorCode->value];
    }
}
$commit = trim((string) shell_exec('git -C '.escapeshellarg($source).' rev-parse HEAD'));
$fancyGit = \Composer\InstalledVersions::getPrettyVersion('particle-academy/fancy-git');
$out = ['_source' => $commit, '_fancyGit' => $fancyGit, 'token' => TOKEN, 'rows' => $rows, 'baseUrls' => $baseUrls];
file_put_contents(__DIR__.'/../tests/fixtures/php-reference.json', json_encode($out, JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PRESERVE_ZERO_FRACTION)."\n");
fwrite(STDOUT, count($rows).' rows, '.count($baseUrls)." base URLs\n");
