// One hard-coded on-device Chinese model. No resource downloads, process
// arguments carrying text, remote fallback, generated prose or file writes.
#import <Foundation/Foundation.h>
#import <NaturalLanguage/NaturalLanguage.h>
#include <math.h>

static int report(NSDictionary *value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:NULL];
    if (!data || data.length > 4096) return 4;
    [[NSFileHandle fileHandleWithStandardOutput] writeData:data];
    return 0;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) return 2;
        BOOL check = !strcmp(argv[1], "--check");
        if (!check && strcmp(argv[1], "--distances")) return 2;
        NLLanguage lang = NLLanguageSimplifiedChinese;
        NSIndexSet *revisions = [NLEmbedding supportedSentenceEmbeddingRevisionsForLanguage:lang];
        NSUInteger rev = [NLEmbedding currentSentenceEmbeddingRevisionForLanguage:lang];
        if (![revisions containsIndex:rev]) return 3;
        NLEmbedding *model = [NLEmbedding sentenceEmbeddingForLanguage:lang revision:rev];
        if (!model || !model.dimension || model.revision != rev) return 3;
        if (check) return report(@{@"revision":@(rev), @"dimension":@(model.dimension)});
        NSData *input = [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile];
        if (input.length > 131072) return 2;
        NSDictionary *batch = [NSJSONSerialization JSONObjectWithData:input options:0 error:NULL];
        if (![batch isKindOfClass:NSDictionary.class] || batch.count != 4 ||
            ![@(rev) isEqual:batch[@"revision"]] ||
            ![@(model.dimension) isEqual:batch[@"dimension"]]) return 2;
        NSArray *rows = batch[@"rows"];
        NSString *query = batch[@"query"];
        if (![query isKindOfClass:NSString.class] || !query.length || query.length > 1024 ||
            ![rows isKindOfClass:NSArray.class] || !rows.count || rows.count > 48) return 2;
        NSMutableArray *result = [NSMutableArray array];
        for (NSString *passage in rows) {
            @autoreleasepool {
                if (![passage isKindOfClass:NSString.class] ||
                    !passage.length || passage.length > 2048) return 2;
                NLDistance d = [model distanceBetweenString:query andString:passage
                                           distanceType:NLDistanceTypeCosine];
                if (!isfinite(d) || d < 0 || d > 2) return 3;
                [result addObject:@(d)];
            }
        }
        return report(@{@"distances":result, @"revision":@(rev), @"dimension":@(model.dimension)});
    }
}
