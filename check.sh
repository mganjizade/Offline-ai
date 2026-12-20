#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
./up.sh
curl --noproxy '*' -fsS --compressed http://127.0.0.1:8080/ -o /dev/null
./ask -m general 'فقط نام پایتخت ایران را بنویس.'
./ask -m code 'پیچیدگی زمانی جستوجوی دودویی روی یک vector مرتب در C++ چیست؟ در یک جمله به فارسی پاسخ بده.'
