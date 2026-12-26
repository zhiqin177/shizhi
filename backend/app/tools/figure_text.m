// Local Vision OCR for an already verified reading attachment. No paths or URLs.
#import <Foundation/Foundation.h>
#import <ImageIO/ImageIO.h>
#import <Vision/Vision.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc == 2 && strcmp(argv[1], "--available") == 0) {
            VNRecognizeTextRequest *probe = [VNRecognizeTextRequest new];
            probe.revision = VNRecognizeTextRequestRevision3;
            probe.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
            NSArray *languages = [probe supportedRecognitionLanguagesAndReturnError:NULL];
            return [languages containsObject:@"zh-Hans"] && [languages containsObject:@"en-US"] ? 0 : 1;
        }
        NSData *input = [[NSFileHandle fileHandleWithStandardInput] readDataOfLength:2097153];
        if (input.length > 2097152 || input.length < 24 ||
            memcmp(input.bytes, "\x89PNG\r\n\x1a\n", 8)) return 2;
        CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)input, NULL);
        if (!source || CGImageSourceGetCount(source) != 1) return 2;
        NSDictionary *attrs = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL));
        CFRelease(source);
        NSInteger width = [attrs[(__bridge NSString *)kCGImagePropertyPixelWidth] integerValue];
        NSInteger height = [attrs[(__bridge NSString *)kCGImagePropertyPixelHeight] integerValue];
        if (width < 100 || height < 100 || width > 4096 || height > 4096 ||
            width * height > 4000000) return 2;
        VNRecognizeTextRequest *request = [VNRecognizeTextRequest new];
        request.revision = VNRecognizeTextRequestRevision3;
        request.recognitionLanguages = @[@"zh-Hans", @"en-US"];
        request.usesLanguageCorrection = NO;
        request.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
        VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithData:input options:@{}];
        if (![handler performRequests:@[request] error:NULL] || request.results.count > 256) return 3;
        NSMutableArray *boxes = [NSMutableArray array];
        NSUInteger total = 0;
        for (VNRecognizedTextObservation *obs in request.results) {
            VNRecognizedText *best = [obs topCandidates:1].firstObject;
            if (!best) continue;
            total += best.string.length;
            if (best.string.length > 1024 || total > 32768) return 4;
            CGRect b = obs.boundingBox;
            [boxes addObject:@{@"text":best.string, @"confidence":@(best.confidence),
                @"rect":@[@(b.origin.x), @(1-CGRectGetMaxY(b)), @(b.size.width), @(b.size.height)]}];
        }
        NSDictionary *out = @{@"engine":@"Apple Vision", @"revision":@(request.revision),
            @"width":@(width), @"height":@(height), @"boxes":boxes};
        NSData *data = [NSJSONSerialization dataWithJSONObject:out options:0 error:NULL];
        if (!data || data.length > 262144) return 5;
        [[NSFileHandle fileHandleWithStandardOutput] writeData:data];
        return 0;
    }
}
